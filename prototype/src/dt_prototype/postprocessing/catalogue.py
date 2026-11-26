"""KPI catalogue: one row per KPI and variant, read from ``kpi_catalogue.csv``.

Columns (all text): ``kpi_id, variant, name, family, unit, source_class,
rule_kind, basis, numerator, denominator, params, status, catalogue_method,
notes``.

- ``source_class``: ``calculated``, ``recorded`` or ``external``.
- ``status``: ``active`` (computed now), ``deferred`` (a later work package
  activates it; ``notes`` names it) or ``future_release`` (not planned in
  this release; ``notes`` says why).
- ``basis``: ``simulated``, ``measured`` or ``recorded``.
- ``numerator`` and ``denominator`` are stream references
  ``stream:column`` with an optional filter on identity columns,
  ``stream:column[key=value1|value2;key2=value3]``.
- ``params`` is a JSON object (blank means ``{}``); see :data:`PARAM_KEYS`.

The loader rejects unknown columns, rule kinds, statuses and streams,
duplicate ``(kpi_id, variant)`` pairs and malformed references. An active row
must use a rule kind implemented in this release.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re

import pandas as pd

CATALOGUE_COLUMNS = ("kpi_id", "variant", "name", "family", "unit", "source_class", "rule_kind", "basis",
                     "numerator", "denominator", "params", "status", "catalogue_method", "notes")
SOURCE_CLASSES = ("calculated", "recorded", "external")
STATUSES = ("active", "deferred", "future_release")
BASES = ("simulated", "measured", "recorded")
# Every rule kind named in the plan, plus renewable_share (E12). Rows using a
# kind that is not yet implemented can only be deferred or future_release.
RULE_KINDS = ("intensity", "ratio", "scaled", "delta", "exceedance", "statistic", "model_parameter",
              "model_metric", "mv", "gap", "payback", "recorded", "compliance", "renewable_share")
IMPLEMENTED_RULES = ("intensity", "ratio", "scaled", "delta", "payback", "recorded", "compliance",
                     "renewable_share", "exceedance", "model_metric", "model_parameter", "mv", "gap")
# Rules that take no stream reference: their inputs are fixed by the rule.
NO_REFERENCE_RULES = ("recorded", "compliance", "renewable_share", "model_metric", "model_parameter", "mv",
                      "gap")
MODEL_METRICS = ("cv_rmse", "nmbe", "normalised_residual", "fsu_fraction", "fsu_absolute")
MODEL_PARAMETERS = ("heating_slope_W_K", "heating_change_point_C")
MV_QUANTITIES = ("normalised_baseline", "savings_percent", "carbon_savings", "cost_savings")
GAP_QUANTITIES = ("energy_gap", "carbon_gap", "cv_rmse", "nmbe")  # postprocessing/alignment.py
STREAMS = ("energy.annual", "energy.monthly", "energy.interval", "service.annual", "energy.manifest",
           "thermal.dynamic", "facts", "inverse.predictions", "inverse.metrics", "inverse.parameters",
           "asset.results", "sensor", "recorded")
SCOPES = ("building", "portfolio")
DELTA_OUTPUTS = ("absolute", "percent")
EXCEEDANCE_OUTPUTS = ("hours_outside", "hours_above", "percent_outside", "percent_inside",
                      "tm52_criteria_failed", "tm52_hours_pct", "tm52_daily_weighted_max", "tm52_peak_delta_K")
COMFORT_QUANTITIES = ("pmv", "operative_temperature", "air_temperature", "adaptive_category")
BAND_SETTINGS = ("pmv_band", "overheating_threshold_C", "contract_band_C")
RENEWABLE_METHODS = ("on_site_share", "iso52000_rer")
# factor: constant multiplier (default 1); factor_setting: name of a numeric
# settings value used as multiplier instead; scopes: subset of SCOPES (default
# both); group_by: identity columns of the stream that split the result (they
# form boundary_id); boundary_id: fixed boundary label; monthly_status: status
# given to rows computed from monthly-resolution runs; output: delta as
# "absolute" (baseline - alternative) or "percent" of the baseline; method:
# renewable_share method; conditions: compliance conditions "KPI:variant";
# annualise: "study_period" divides asset results by their study period;
# weight: column weighting the portfolio mean (MCI by mass); add_operation:
# energy.annual column per area added to an annualised asset value (C2).
PARAM_KEYS = ("factor", "factor_setting", "scopes", "group_by", "boundary_id", "monthly_status", "output",
              "method", "conditions", "annualise", "weight", "add_operation", "band_setting", "metric", "parameter",
              "basis", "quantity", "free_running")
_CONDITION = re.compile(r"^[A-Za-z][A-Za-z0-9_]*:[a-z0-9][a-z0-9_]*$")

_REFERENCE = re.compile(r"^(?P<stream>[a-z]+(?:\.[a-z]+)?):(?P<column>[A-Za-z][A-Za-z0-9_]*)"
                        r"(?:\[(?P<filter>[^\[\]]+)\])?$")
_FILTER_KEY = re.compile(r"^[a-z][a-z0-9_]*$")
_KPI_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_VARIANT = re.compile(r"^[a-z0-9][a-z0-9_]*$")
_SETTING = re.compile(r"^[a-z][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class StreamRef:
    """``stream:column[filters]``; filters keep rows whose column is in the values."""

    stream: str
    column: str
    filters: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def __str__(self) -> str:
        if not self.filters:
            return f"{self.stream}:{self.column}"
        text = ";".join(f"{key}={'|'.join(values)}" for key, values in self.filters)
        return f"{self.stream}:{self.column}[{text}]"


def parse_reference(text: str) -> StreamRef:
    """Parse a stream reference; raise ``ValueError`` when malformed."""
    match = _REFERENCE.match(text.strip())
    if not match:
        raise ValueError(f"malformed stream reference {text!r}; expected stream:column[key=value|value;...]")
    if match["stream"] not in STREAMS:
        raise ValueError(f"unknown stream {match['stream']!r} in {text!r}")
    filters = []
    if match["filter"]:
        seen = set()
        for clause in match["filter"].split(";"):
            if clause.count("=") != 1:
                raise ValueError(f"malformed filter {clause!r} in {text!r}")
            key, raw = (part.strip() for part in clause.split("="))
            values = tuple(value.strip() for value in raw.split("|"))
            if not _FILTER_KEY.match(key) or key in seen or not values or any(not v for v in values):
                raise ValueError(f"malformed filter {clause!r} in {text!r}")
            if len(set(values)) != len(values):
                raise ValueError(f"repeated filter value in {text!r}")
            seen.add(key)
            filters.append((key, values))
    return StreamRef(match["stream"], match["column"], tuple(filters))


@dataclass(frozen=True)
class CatalogueRow:
    kpi_id: str
    variant: str
    name: str
    family: str
    unit: str
    source_class: str
    rule_kind: str
    basis: str
    numerator: StreamRef | None
    denominator: StreamRef | None
    params: dict = field(default_factory=dict, hash=False, compare=False)
    status: str = "active"
    catalogue_method: str = ""
    notes: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.kpi_id, self.variant)

    @property
    def factor(self) -> float:
        return float(self.params.get("factor", 1.0))

    @property
    def scopes(self) -> tuple[str, ...]:
        return tuple(self.params.get("scopes", SCOPES))

    @property
    def group_by(self) -> tuple[str, ...]:
        return tuple(self.params.get("group_by", ()))


def _reject_constant(value):
    raise ValueError(f"non-finite constant {value}")


def _params(text: str, label: str) -> dict:
    if not text.strip():
        return {}
    try:
        params = json.loads(text, parse_constant=_reject_constant)
    except ValueError as error:
        raise ValueError(f"{label}: params is not valid JSON ({error})") from error
    if not isinstance(params, dict):
        raise ValueError(f"{label}: params must be a JSON object")
    unknown = set(params) - set(PARAM_KEYS)
    if unknown:
        raise ValueError(f"{label}: unknown params {sorted(unknown)}")
    if "factor" in params:
        value = params["factor"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{label}: factor must be a positive finite number")
    if "factor" in params and "factor_setting" in params:
        raise ValueError(f"{label}: give factor or factor_setting, not both")
    if "factor_setting" in params and (not isinstance(params["factor_setting"], str)
                                       or not _SETTING.match(params["factor_setting"])):
        raise ValueError(f"{label}: factor_setting must name a settings field")
    if "scopes" in params:
        scopes = params["scopes"]
        if (not isinstance(scopes, list) or not scopes or len(set(scopes)) != len(scopes)
                or any(scope not in SCOPES for scope in scopes)):
            raise ValueError(f"{label}: scopes must be a non-empty subset of {list(SCOPES)}")
    if "group_by" in params:
        group = params["group_by"]
        if (not isinstance(group, list) or not group or len(set(group)) != len(group)
                or any(not isinstance(key, str) or not _FILTER_KEY.match(key) for key in group)):
            raise ValueError(f"{label}: group_by must be a non-empty list of column names")
    for key in ("boundary_id", "monthly_status"):
        if key in params and (not isinstance(params[key], str) or not _FILTER_KEY.match(params[key])):
            raise ValueError(f"{label}: {key} must be a lower-case identifier")
    if "output" in params and params["output"] not in DELTA_OUTPUTS + EXCEEDANCE_OUTPUTS:
        raise ValueError(f"{label}: output must be one of {list(DELTA_OUTPUTS + EXCEEDANCE_OUTPUTS)}")
    for key, allowed in (("metric", MODEL_METRICS), ("parameter", MODEL_PARAMETERS), ("quantity", MV_QUANTITIES + GAP_QUANTITIES),
                         ("basis", ("metered", "heat"))):
        if key in params and params[key] not in allowed:
            raise ValueError(f"{label}: {key} must be one of {list(allowed)}")
    if "band_setting" in params and params["band_setting"] not in BAND_SETTINGS:
        raise ValueError(f"{label}: band_setting must be one of {list(BAND_SETTINGS)}")
    if "method" in params and params["method"] not in RENEWABLE_METHODS:
        raise ValueError(f"{label}: method must be one of {list(RENEWABLE_METHODS)}")
    if "conditions" in params:
        conditions = params["conditions"]
        if (not isinstance(conditions, list) or not conditions or len(set(conditions)) != len(conditions)
                or any(not isinstance(item, str) or not _CONDITION.match(item) for item in conditions)):
            raise ValueError(f"{label}: conditions must be a non-empty list of unique 'KPI:variant' names")
    if "annualise" in params and params["annualise"] != "study_period":
        raise ValueError(f"{label}: annualise supports only 'study_period'")
    for key in ("weight", "add_operation"):
        if key in params and (not isinstance(params[key], str) or not _SETTING.match(params[key])):
            raise ValueError(f"{label}: {key} must name a column")
    return params


def _row(record: dict, line: int) -> CatalogueRow:
    label = f"catalogue line {line} ({record['kpi_id']}:{record['variant']})"
    if not _KPI_ID.match(record["kpi_id"]):
        raise ValueError(f"{label}: invalid kpi_id")
    if not _VARIANT.match(record["variant"]):
        raise ValueError(f"{label}: variant must be a lower-case identifier")
    for column, allowed in (("source_class", SOURCE_CLASSES), ("status", STATUSES), ("basis", BASES),
                            ("rule_kind", RULE_KINDS)):
        if record[column] not in allowed:
            raise ValueError(f"{label}: {column} {record[column]!r} not in {list(allowed)}")
    for column in ("name", "family", "unit"):
        if not record[column]:
            raise ValueError(f"{label}: {column} must not be empty")
    try:
        numerator = parse_reference(record["numerator"]) if record["numerator"] else None
        denominator = parse_reference(record["denominator"]) if record["denominator"] else None
    except ValueError as error:
        raise ValueError(f"{label}: {error}") from error
    params = _params(record["params"], label)
    row = CatalogueRow(record["kpi_id"], record["variant"], record["name"], record["family"], record["unit"],
                       record["source_class"], record["rule_kind"], record["basis"], numerator, denominator,
                       params, record["status"], record["catalogue_method"], record["notes"])
    if row.status != "active":
        if not row.notes:
            raise ValueError(f"{label}: a {row.status} row needs a note naming when or why")
        return row
    if row.rule_kind not in IMPLEMENTED_RULES:
        raise ValueError(f"{label}: rule kind {row.rule_kind!r} is not implemented in this release; "
                         "mark the row deferred")
    _check_active(row, label)
    return row


def _check_active(row: CatalogueRow, label: str) -> None:
    """Shape checks of an active row, per rule kind."""
    numerator, denominator, kind = row.numerator, row.denominator, row.rule_kind
    if kind in NO_REFERENCE_RULES:
        if numerator is not None or denominator is not None:
            raise ValueError(f"{label}: {kind} takes no numerator or denominator")
        if kind == "recorded" and (row.basis != "recorded" or row.source_class == "calculated"):
            raise ValueError(f"{label}: recorded rows need basis recorded and source_class recorded or external")
        if kind == "compliance" and "conditions" not in row.params:
            raise ValueError(f"{label}: compliance needs params.conditions")
        if kind == "renewable_share" and "method" not in row.params:
            raise ValueError(f"{label}: renewable_share needs params.method")
        required = {"model_metric": "metric", "model_parameter": "parameter", "mv": "quantity",
                    "gap": "quantity"}.get(kind)
        if required and required not in row.params:
            raise ValueError(f"{label}: {kind} needs params.{required}")
        allowed = {"mv": MV_QUANTITIES, "gap": GAP_QUANTITIES}.get(kind)
        if allowed and row.params["quantity"] not in allowed:
            raise ValueError(f"{label}: {kind} quantity must be one of {list(allowed)}")
        return
    if numerator is None:
        raise ValueError(f"{label}: an active row needs a numerator")
    if kind == "exceedance":
        if denominator is not None or numerator.stream not in ("thermal.dynamic", "sensor"):
            raise ValueError(f"{label}: exceedance reads one thermal.dynamic or sensor quantity")
        if numerator.column not in COMFORT_QUANTITIES or numerator.filters:
            raise ValueError(f"{label}: exceedance quantity must be one of {list(COMFORT_QUANTITIES)}")
        if row.params.get("output") not in EXCEEDANCE_OUTPUTS:
            raise ValueError(f"{label}: exceedance needs params.output in {list(EXCEEDANCE_OUTPUTS)}")
        tm52 = row.params["output"].startswith("tm52_")
        if tm52 and (numerator.stream != "thermal.dynamic" or numerator.column != "operative_temperature"):
            raise ValueError(f"{label}: TM52 outputs read thermal.dynamic:operative_temperature")
        if numerator.column != "adaptive_category" and not tm52 and "band_setting" not in row.params:
            raise ValueError(f"{label}: exceedance needs params.band_setting")
        if "free_running" in row.params and row.params["free_running"] is not True:
            raise ValueError(f"{label}: free_running must be true when given")
        return
    if kind == "delta":
        if denominator is not None:
            raise ValueError(f"{label}: a delta of a quotient is not implemented; give the column as numerator only")
        if numerator.stream != "energy.annual" or row.params.get("output") not in DELTA_OUTPUTS:
            raise ValueError(f"{label}: delta needs an energy.annual numerator and params.output")
        return
    if kind == "payback":
        if numerator.stream != "asset.results" or denominator is None or denominator.stream != "energy.annual":
            raise ValueError(f"{label}: payback needs an asset.results investment and an energy.annual cost column")
        return
    if kind == "scaled":
        if denominator is not None:
            raise ValueError(f"{label}: scaled takes no denominator")
    elif denominator is None:
        raise ValueError(f"{label}: {kind} needs a denominator")
    if kind == "intensity" and (denominator.stream != "facts" or denominator.filters):
        raise ValueError(f"{label}: intensity divides by a reference area from the facts stream")
    if kind == "ratio" and (denominator.stream != numerator.stream):
        raise ValueError(f"{label}: ratio needs numerator and denominator from the same stream")
    if kind == "ratio" and denominator.filters != numerator.filters:
        raise ValueError(f"{label}: ratio needs the same filter on numerator and denominator")
    if numerator.stream == "facts" and "portfolio" in row.scopes:
        raise ValueError(f"{label}: facts values are per building; set scopes to [\"building\"]")
    if ("annualise" in row.params or "weight" in row.params) and numerator.stream != "asset.results":
        raise ValueError(f"{label}: annualise and weight apply to asset.results only")
    if "add_operation" in row.params and "annualise" not in row.params:
        raise ValueError(f"{label}: add_operation needs annualise")


def load_catalogue(path: str | Path) -> list[CatalogueRow]:
    """Read and validate a catalogue file; rows keep the file order."""
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if tuple(frame.columns) != CATALOGUE_COLUMNS:
        raise ValueError(f"{path}: catalogue columns must be exactly {list(CATALOGUE_COLUMNS)}")
    if frame.empty:
        raise ValueError(f"{path}: catalogue has no rows")
    frame = frame.apply(lambda column: column.str.strip())
    rows = [_row(record, line) for line, record in enumerate(frame.to_dict("records"), start=2)]
    keys = [row.key for row in rows]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise ValueError(f"{path}: duplicate (kpi_id, variant) pairs {duplicates}")
    return rows
