"""Stream readers: completed exports in, tidy validated frames out.

Each reader checks completeness before returning anything, in the same way as
``scripts/postprocess_energy.py``: a complete source manifest, twelve unique
months per building-year, exactly one model, representation and resolution
per building, and building coverage equal to the manifest's cases. Missing
data is rejected, never replaced by zeros. Identifiers are read as text.

Annual values are sums of the twelve monthly rows, grouped by
:data:`IDENTITY`, which is also how ``postprocess_energy.py`` forms them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from dt_prototype.common.building_facts import FACT_COLUMNS
from dt_prototype.common.json_io import load_json

IDENTITY = ["building_id", "model", "representation", "resolution", "year"]
SERVICE_KEYS = ["service", "technology", "carrier"]
RESOLUTIONS = ("dynamic", "monthly")
_TEXT = ["building_id", "model", "representation", "resolution", "period_id"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_csv(path: Path, text_columns) -> pd.DataFrame:
    header = pd.read_csv(path, nrows=0, encoding="utf-8-sig").columns
    dtypes = {column: str for column in header if column in text_columns or column.endswith(("_id", "_name"))}
    return pd.read_csv(path, dtype=dtypes, keep_default_na=False, encoding="utf-8-sig",
                       float_precision="round_trip")


def _nonempty_text(frame: pd.DataFrame, columns, label: str) -> None:
    for column in columns:
        values = frame[column]
        if values.isna().any() or not values.map(lambda x: isinstance(x, str) and bool(x.strip())).all():
            raise ValueError(f"{label}: {column} must be non-empty text")


def annual_from_monthly(frame: pd.DataFrame, extra_keys=(), label: str = "energy table") -> pd.DataFrame:
    """Validate a monthly table and sum it to building-years.

    ``frame`` has the identity columns, ``period_id`` (YYYY-MM), optional
    ``extra_keys`` (e.g. service, technology, carrier) and numeric value
    columns ending in ``_kWh``, ``_kgCO2e``, ``_cost`` or ``_credit``. Every
    value column is summed; no other column is carried.
    """
    extra_keys = list(extra_keys)
    keys = ["building_id", "model", "representation", "resolution", "period_id", *extra_keys]
    missing = set(keys) - set(frame)
    if frame.empty or missing:
        raise ValueError(f"{label}: empty or missing columns {sorted(missing)}")
    _nonempty_text(frame, keys, label)
    if not frame.period_id.str.fullmatch(r"\d{4}-(0[1-9]|1[0-2])").all():
        raise ValueError(f"{label}: period_id must be YYYY-MM")
    if not frame.resolution.isin(RESOLUTIONS).all():
        raise ValueError(f"{label}: unsupported resolution")
    values = [column for column in frame.columns
              if column.endswith(("_kWh", "_kgCO2e", "_cost", "_credit")) and column not in keys]
    for column in values:
        series = frame[column]
        if (not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series)
                or not np.isfinite(series.to_numpy(dtype=float)).all()):
            raise ValueError(f"{label}: {column} must be finite numbers")
    # One row per building-month (and service); a second model or representation
    # for the same building is an alternative, never an addition.
    if frame.duplicated(["building_id", "period_id", *extra_keys]).any():
        raise ValueError(f"{label}: duplicate building-month or several model/representation alternatives")
    frame = frame.assign(year=frame.period_id.str[:4])
    months = {f"{month:02d}" for month in range(1, 13)}
    for _, group in frame.groupby(["building_id", "year", *extra_keys], sort=False):
        if (len(group) != 12 or set(group.period_id.str[-2:]) != months
                or any(group[c].nunique() != 1 for c in ("model", "representation", "resolution"))):
            raise ValueError(f"{label}: each building-year must have 12 months of one model, "
                             "representation and resolution")
    for _, group in frame.groupby(["building_id", "year"], sort=False):
        if any(group[c].nunique() != 1 for c in ("model", "representation", "resolution")):
            raise ValueError(f"{label}: one model, representation and resolution per building-year")
    annual = frame.groupby(IDENTITY + extra_keys, as_index=False, sort=True)[values].sum()
    if not np.isfinite(annual[values].to_numpy(dtype=float)).all():
        raise ValueError(f"{label}: annual sum overflow")
    return annual


@dataclass
class Facts:
    path: Path
    frame: pd.DataFrame  # building rows only: building_id, fact_id, value
    manifest: dict
    hashes: dict = field(default_factory=dict)
    areas_only: bool = False  # built from reference_areas.csv alone (no envelope facts)
    zones: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(
        columns=["building_id", "zone_id", "fact_id", "value"]))  # zone rows of building_facts.csv

    def area(self, basis: str) -> pd.Series:
        rows = self.frame[self.frame.fact_id == basis]
        return rows.set_index("building_id")["value"]

    def value(self, building_id: str, fact_id: str) -> float | None:
        rows = self.frame[(self.frame.building_id == building_id) & (self.frame.fact_id == fact_id)]
        return None if rows.empty else float(rows.value.iloc[0])

    @property
    def geometry_hash(self) -> str | None:
        return self.manifest.get("input_hashes", {}).get("geometry")


def read_facts(path: str | Path, area_basis: str) -> Facts:
    """``building_facts.csv`` with the ``manifest.json`` written beside it by dt-building-facts."""
    path = Path(path).resolve()
    manifest_path = path.parent / "manifest.json"
    if not path.is_file() or not manifest_path.is_file():
        raise FileNotFoundError(f"facts: need {path} and the manifest.json beside it")
    manifest = load_json(manifest_path)
    if manifest.get("status") != "complete" or manifest.get("tool") != "dt-building-facts":
        raise ValueError("facts: manifest must come from a complete dt-building-facts run")
    frame = pd.read_csv(path, dtype={"building_id": str, "zone_id": str, "fact_id": str, "unit": str, "source": str},
                        keep_default_na=False, encoding="utf-8-sig", float_precision="round_trip")
    if tuple(frame.columns) != FACT_COLUMNS:
        raise ValueError(f"facts: columns must be {list(FACT_COLUMNS)}")
    if frame.duplicated(["building_id", "zone_id", "fact_id"]).any():
        raise ValueError("facts: duplicate building/zone/fact rows")
    _nonempty_text(frame, ["building_id", "fact_id"], "facts")
    values = pd.to_numeric(frame.value, errors="coerce")
    if values.isna().any() or not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError("facts: every value must be a finite number")
    frame = frame.assign(value=values.astype(float))
    buildings = frame[frame.zone_id == ""][["building_id", "fact_id", "value", "unit"]].reset_index(drop=True)
    area = buildings[buildings.fact_id == area_basis]
    if area.building_id.nunique() != buildings.building_id.nunique() or (area.value <= 0).any():
        raise ValueError(f"facts: every building needs a positive {area_basis}")
    zones = frame[frame.zone_id != ""][["building_id", "zone_id", "fact_id", "value"]].reset_index(drop=True)
    return Facts(path, buildings, manifest, {str(path): sha256(path), str(manifest_path): sha256(manifest_path)},
                 zones=zones)


@dataclass
class EnergyRun:
    selection: object
    manifest: dict
    annual: pd.DataFrame
    service: pd.DataFrame
    plant: pd.DataFrame
    currency: str
    hashes: dict = field(default_factory=dict)

    @property
    def run_id(self) -> str:
        return self.selection.run_id


def read_energy_run(selection) -> EnergyRun:
    """Read one selected shared-energy run (Energy_carriers output folder)."""
    folder = Path(selection.results)
    paths = {name: folder / name for name in ("manifest.json", "energy_monthly.csv", "service_monthly.csv")}
    for name, path in paths.items():
        if not path.is_file():
            raise FileNotFoundError(f"run {selection.run_id}: missing {path}")
    hashes = {str(path): sha256(path) for path in paths.values()}
    manifest = load_json(paths["manifest.json"])
    if manifest.get("status") != "complete" or not manifest.get("thermal_boundary"):
        raise ValueError(f"run {selection.run_id}: need a complete shared-energy run with a declared thermal boundary")
    reps = set(selection.representations)
    cases = [case for case in manifest.get("cases", [])
             if case.get("model") == selection.model and case.get("representation") in reps]
    expected = {str(case["building_id"]) for case in cases}
    if not expected:
        raise ValueError(f"run {selection.run_id}: the manifest has no case for model {selection.model!r} "
                         f"and representations {sorted(reps)}")
    label = f"run {selection.run_id}"

    def selected(frame):
        if not {"model", "representation"} <= set(frame):
            raise ValueError(f"{label}: missing model/representation columns")
        return frame[frame.model.eq(selection.model) & frame.representation.isin(reps)]

    monthly = selected(_read_csv(paths["energy_monthly.csv"], _TEXT))
    if set(monthly.building_id) != expected:
        raise ValueError(f"{label}: selected building coverage disagrees with the manifest cases")
    annual = annual_from_monthly(monthly, label=f"{label} energy_monthly.csv")
    service_monthly = selected(_read_csv(paths["service_monthly.csv"], _TEXT + SERVICE_KEYS))
    if set(service_monthly.building_id) != expected:
        raise ValueError(f"{label}: service table coverage disagrees with the manifest cases")
    service = annual_from_monthly(service_monthly, SERVICE_KEYS, label=f"{label} service_monthly.csv")
    currencies = {case.get("currency") for case in cases}
    if len(currencies) != 1 or not isinstance(next(iter(currencies)), str):
        raise ValueError(f"{label}: the selected cases must share one currency")
    plant_rows = [building for building in manifest.get("buildings", []) if str(building.get("building_id")) in expected]
    if {str(b["building_id"]) for b in plant_rows} != expected or len(plant_rows) != len(expected):
        raise ValueError(f"{label}: manifest buildings disagree with the selected cases")
    plant = pd.DataFrame({"building_id": [str(b["building_id"]) for b in plant_rows],
                          "pv_capacity_kWp": [b.get("pv_capacity_kWp") for b in plant_rows]})
    capacity = pd.to_numeric(plant.pv_capacity_kWp, errors="coerce")
    if capacity.isna().any() or not np.isfinite(capacity).all() or (capacity < 0).any():
        raise ValueError(f"{label}: pv_capacity_kWp must be a finite non-negative number for every building")
    identity = annual[IDENTITY].drop_duplicates()
    plant = identity.merge(plant.assign(pv_capacity_kWp=capacity.astype(float)), on="building_id",
                           how="left", validate="many_to_one").sort_values(IDENTITY, kind="stable")
    return EnergyRun(selection, manifest, annual, service, plant.reset_index(drop=True),
                     next(iter(currencies)), hashes)


# --- WP3 sources -------------------------------------------------------------

RECORDED_COLUMNS = ("kpi_id", "variant", "building_id", "scenario_id", "period", "value", "unit", "method",
                    "source", "evidence", "recorded_on", "status")
RECORDED_STATUSES = ("complete", "provisional")
TARGET_COLUMNS = ("kpi_id", "variant", "scope", "comparator", "value", "value_high", "unit", "source", "note")
TARGET_SCOPES = ("building", "portfolio", "all")
ASSET_COLUMNS = ("assessment_id", "building_id", "module", "metric_id", "life_cycle_stage", "unit", "value_basis",
                 "study_period_years", "currency", "price_year", "value", "mass_kg", "status")


def _text_table(path: Path, columns: tuple, label: str) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if tuple(frame.columns) != columns:
        raise ValueError(f"{label}: columns must be exactly {list(columns)}")
    return frame.apply(lambda column: column.str.strip())


def _numbers(series: pd.Series, label: str, blank_ok: bool = False) -> pd.Series:
    blank = series.eq("")
    values = pd.to_numeric(series.where(~blank), errors="coerce")
    bad = (values.isna() & ~blank) | (blank & (not blank_ok))
    if bad.any() or not np.isfinite(values.dropna().to_numpy(dtype=float)).all():
        raise ValueError(f"{label}: values must be finite numbers")
    return values.astype(float)


def read_recorded(path: str | Path) -> pd.DataFrame:
    """``recorded_kpis.csv``: values entered on the platform, passed through after checks."""
    path = Path(path)
    frame = _text_table(path, RECORDED_COLUMNS, "recorded KPIs")
    if frame.empty:
        raise ValueError("recorded KPIs: no rows")
    _nonempty_text(frame, ["kpi_id", "variant", "unit", "source", "recorded_on", "status"], "recorded KPIs")
    if not frame.status.isin(RECORDED_STATUSES).all():
        raise ValueError(f"recorded KPIs: status must be one of {list(RECORDED_STATUSES)}")
    dates = pd.to_datetime(frame.recorded_on, format="%Y-%m-%d", errors="coerce")
    if dates.isna().any():
        raise ValueError("recorded KPIs: recorded_on must be a date YYYY-MM-DD")
    keys = ["kpi_id", "variant", "building_id", "scenario_id", "period"]
    if frame.duplicated(keys).any():
        raise ValueError("recorded KPIs: duplicate kpi/variant/building/scenario/period rows")
    return frame.assign(value=_numbers(frame.value, "recorded KPIs value"))


def read_targets(path: str | Path) -> pd.DataFrame:
    """``targets.csv``: editable thresholds joined to the KPI rows."""
    from .rules import COMPARATORS
    path = Path(path)
    frame = _text_table(path, TARGET_COLUMNS, "targets")
    _nonempty_text(frame, ["kpi_id", "variant", "scope", "comparator", "unit"], "targets")
    if not frame.scope.isin(TARGET_SCOPES).all():
        raise ValueError(f"targets: scope must be one of {list(TARGET_SCOPES)}")
    if not frame.comparator.isin(COMPARATORS).all():
        raise ValueError(f"targets: comparator must be one of {list(COMPARATORS)}")
    between = frame.comparator.eq("between")
    if frame.value_high[~between].ne("").any() or frame.value_high[between].eq("").any():
        raise ValueError("targets: value_high is required for between and only for between")
    frame = frame.assign(value=_numbers(frame.value, "targets value"),
                         value_high=_numbers(frame.value_high, "targets value_high", blank_ok=True))
    if (frame.value[between] > frame.value_high[between]).any():
        raise ValueError("targets: between needs value <= value_high")
    if frame.duplicated(["kpi_id", "variant", "scope"]).any():
        raise ValueError("targets: duplicate kpi/variant/scope rows")
    for (kpi, variant), group in frame.groupby(["kpi_id", "variant"]):
        if "all" in set(group.scope) and len(group) > 1:
            raise ValueError(f"targets: {kpi}:{variant} has scope all and another scope")
    return frame


@dataclass
class AssetResults:
    selection: object
    frame: pd.DataFrame  # building rows of one assessment_id (ASSET_COLUMNS)
    hashes: dict = field(default_factory=dict)


def read_assessment(selection) -> AssetResults:
    """Building results of an Assessment run (``dt-assessment`` output folder)."""
    folder = Path(selection.results)
    paths = {name: folder / name for name in ("manifest.json", "building_asset_results.csv")}
    for path in paths.values():
        if not path.is_file():
            raise FileNotFoundError(f"assessment: missing {path}")
    manifest = load_json(paths["manifest.json"])
    if manifest.get("status") != "complete":
        raise ValueError("assessment: the Assessment run must be complete")
    frame = pd.read_csv(paths["building_asset_results.csv"], dtype=str, keep_default_na=False)
    missing = set(ASSET_COLUMNS) - set(frame)
    if missing:
        raise ValueError(f"assessment: building_asset_results.csv lacks {sorted(missing)}")
    frame = frame[frame.assessment_id == selection.assessment_id][list(ASSET_COLUMNS)]
    if frame.empty:
        raise ValueError(f"assessment: no rows for assessment_id {selection.assessment_id!r}")
    for column in ("value", "study_period_years", "mass_kg"):
        frame[column] = pd.to_numeric(frame[column].replace("", np.nan), errors="coerce")
    complete = frame.status.eq("complete")
    if frame.loc[complete, "value"].isna().any():
        raise ValueError("assessment: complete rows need a value")
    return AssetResults(selection, frame.reset_index(drop=True),
                        {str(path): sha256(path) for path in paths.values()})


# --- WP4: reference-area override ----------------------------------------------

REFERENCE_AREA_COLUMNS = ("building_id", "net_conditioned_area_m2", "source", "note")
AREA_TOLERANCE = 1e-6


def read_reference_areas(path: str | Path) -> pd.DataFrame:
    """``reference_areas.csv``: reviewed net conditioned areas, an override of the facts."""
    frame = _text_table(Path(path), REFERENCE_AREA_COLUMNS, "reference areas")
    if frame.empty:
        raise ValueError("reference areas: no rows")
    _nonempty_text(frame, ["building_id", "source"], "reference areas")
    if frame.building_id.duplicated().any():
        raise ValueError("reference areas: duplicate building_id")
    areas = _numbers(frame.net_conditioned_area_m2, "reference areas net_conditioned_area_m2")
    if (areas <= 0).any():
        raise ValueError("reference areas: areas must be positive")
    return frame.assign(net_conditioned_area_m2=areas)


def facts_with_reference_areas(facts: Facts | None, areas: pd.DataFrame, path: Path, basis: str) -> Facts:
    """Combine facts and reference areas: they must agree; areas alone give an area-only source."""
    if facts is None:
        frame = pd.DataFrame({"building_id": areas.building_id, "fact_id": basis,
                              "value": areas.net_conditioned_area_m2, "unit": "m2"})
        return Facts(Path(path), frame.reset_index(drop=True), {}, {str(path): sha256(path)}, areas_only=True)
    known = facts.area(basis)
    for item in areas.itertuples():
        if item.building_id not in known.index:
            raise ValueError(f"reference areas: building {item.building_id} is not in building_facts.csv")
        fact = float(known[item.building_id])
        if abs(item.net_conditioned_area_m2 - fact) > AREA_TOLERANCE * fact:
            raise ValueError(f"reference areas: building {item.building_id} has {item.net_conditioned_area_m2} m2, "
                             f"building_facts.csv {fact} m2; they must agree")
    facts.hashes[str(path)] = sha256(path)
    return facts
