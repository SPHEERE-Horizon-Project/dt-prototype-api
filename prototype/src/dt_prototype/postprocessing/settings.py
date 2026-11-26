"""KPI settings (``kpi_settings.json``), schema version 1.0.

Paths are relative to the settings file. Unknown keys and duplicate JSON keys
are rejected. The ``comfort`` block is validated by ``comfort.parse_comfort``,
``sources.inverse_runs`` and the ``mv`` block by ``inverse.parse_inverse_runs``
and ``inverse.parse_mv``, ``sources.alignments`` (``dt-align`` folders) by
``alignment.parse_alignments``.

``renewable_share.k_exp`` must be 0: E12 is computed without crediting
exported energy. Crediting exports needs the export treatment of
EN ISO 52000-1 to be confirmed first (see docs/kpi_layer.md).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path

from dt_prototype.common.json_io import load_json
from dt_prototype.common.output_paths import validate_run_id

SCHEMA_VERSION = "1.0"
AREA_BASES = ("net_conditioned_area_m2",)
SETTINGS_KEYS = {"schema_version", "settings_id", "description", "catalogue", "select", "area_basis", "sources",
                 "targets", "renewable_share", "comfort", "carbon_price_per_kgCO2e", "mv"}
SOURCE_KEYS = {"facts", "reference_areas", "energy_runs", "pairs", "inverse_runs", "assessment", "recorded",
               "sensors", "alignments"}
RUN_KEYS = {"run_id", "scenario_id", "sample_id", "results", "model", "representations"}
ASSESSMENT_KEYS = {"results", "assessment_id", "scenario_id", "operation_run"}
RENEWABLE_METHODS = ("on_site_share", "iso52000_rer")
# Numeric settings that a catalogue row may name in params.factor_setting.
FACTOR_SETTINGS = ("carbon_price_per_kgCO2e",)


@dataclass(frozen=True)
class EnergyRunSelection:
    run_id: str
    scenario_id: str
    sample_id: str
    results: Path
    model: str
    representations: tuple[str, ...]


@dataclass(frozen=True)
class AssessmentSelection:
    results: Path  # an Assessment output folder (building_asset_results.csv, manifest.json)
    assessment_id: str
    scenario_id: str
    operation_run: str | None  # energy run whose annual operation C2 may add


@dataclass(frozen=True)
class Settings:
    path: Path
    data: dict
    settings_id: str
    catalogue: Path
    select: tuple[str, ...] | None  # None means "all"
    area_basis: str
    facts: Path | None
    energy_runs: tuple[EnergyRunSelection, ...] = ()
    factor_settings: dict = field(default_factory=dict)
    pairs: tuple[tuple[str, str], ...] = ()  # (baseline run_id, alternative run_id)
    recorded: Path | None = None
    assessment: AssessmentSelection | None = None
    targets: Path | None = None
    renewable_methods: tuple[str, ...] = ()
    ambient_heat_technologies: tuple[str, ...] = ()
    reference_areas: Path | None = None
    comfort: object = None  # comfort.Comfort
    sensors: Path | None = None
    inverse_runs: tuple = ()  # inverse.InverseSelection
    mv: object = None  # inverse.MVSettings
    alignments: tuple = ()  # alignment.AlignmentSelection

    def selected(self, kpi_id: str, variant: str) -> bool:
        return self.select is None or kpi_id in self.select or f"{kpi_id}:{variant}" in self.select


def _keys(data, allowed, label):
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be a JSON object")
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"{label}: unknown fields {sorted(unknown)}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be non-empty text")
    return value


def _path(base: Path, value, label) -> Path:
    return (base / _text(value, label)).resolve()


def _run(base: Path, run, label) -> EnergyRunSelection:
    _keys(run, RUN_KEYS, label)
    missing = (RUN_KEYS - {"sample_id"}) - set(run)
    if missing:
        raise ValueError(f"{label}: missing fields {sorted(missing)}")
    for key in ("run_id", "scenario_id"):
        validate_run_id(run[key])
    if "sample_id" in run:
        validate_run_id(run["sample_id"])
    representations = run["representations"]
    if (not isinstance(representations, list) or not representations
            or any(not isinstance(value, str) or not value.strip() for value in representations)
            or len(set(representations)) != len(representations)):
        raise ValueError(f"{label}: representations must be a non-empty list of unique names")
    return EnergyRunSelection(run["run_id"], run["scenario_id"], run.get("sample_id", ""),
                              _path(base, run["results"], f"{label}.results"), _text(run["model"], f"{label}.model"),
                              tuple(representations))


def _existing_file(base: Path, value, label) -> Path:
    path = _path(base, value, label)
    if not path.is_file():
        raise ValueError(f"{label}: file not found: {path}")
    return path


def _pairs(value, runs) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, list):
        raise ValueError("sources.pairs must be a list")
    ids = {run.run_id for run in runs}
    pairs = []
    for index, pair in enumerate(value):
        _keys(pair, {"baseline", "alternative"}, f"sources.pairs[{index}]")
        if set(pair) != {"baseline", "alternative"}:
            raise ValueError(f"sources.pairs[{index}] needs baseline and alternative run ids")
        baseline, alternative = pair["baseline"], pair["alternative"]
        if baseline not in ids or alternative not in ids:
            raise ValueError(f"sources.pairs[{index}]: unknown energy run id")
        if baseline == alternative or (baseline, alternative) in pairs:
            raise ValueError(f"sources.pairs[{index}]: repeated or identical pair")
        pairs.append((baseline, alternative))
    return tuple(pairs)


def _assessment(base: Path, value, runs) -> AssessmentSelection | None:
    if value is None:
        return None
    _keys(value, ASSESSMENT_KEYS, "sources.assessment")
    missing = {"results", "assessment_id", "scenario_id"} - set(value)
    if missing:
        raise ValueError(f"sources.assessment: missing fields {sorted(missing)}")
    validate_run_id(value["scenario_id"])
    operation = value.get("operation_run")
    if operation is not None and operation not in {run.run_id for run in runs}:
        raise ValueError("sources.assessment.operation_run must name an energy run")
    return AssessmentSelection(_path(base, value["results"], "sources.assessment.results"),
                               _text(value["assessment_id"], "sources.assessment.assessment_id"),
                               value["scenario_id"], operation)


def _renewable_share(value):
    if value is None:
        return
    _keys(value, {"methods", "ambient_heat_technologies", "k_exp"}, "renewable_share")
    methods = value.get("methods", [])
    if (not isinstance(methods, list) or len(set(methods)) != len(methods)
            or any(method not in RENEWABLE_METHODS for method in methods)):
        raise ValueError(f"renewable_share.methods must be a subset of {list(RENEWABLE_METHODS)}")
    technologies = value.get("ambient_heat_technologies", [])
    if not isinstance(technologies, list) or any(not isinstance(t, str) or not t.strip() for t in technologies):
        raise ValueError("renewable_share.ambient_heat_technologies must be a list of technology names")
    k_exp = value.get("k_exp", 0)
    if isinstance(k_exp, bool) or not isinstance(k_exp, (int, float)) or not 0 <= k_exp <= 1:
        raise ValueError("renewable_share.k_exp must be a number in [0, 1]")
    if k_exp != 0:
        raise ValueError("renewable_share.k_exp other than 0 is not implemented: crediting exported energy "
                         "needs the EN ISO 52000-1 export treatment to be confirmed")


def load_settings(path: str | Path) -> Settings:
    """Read and validate a settings file."""
    path = Path(path).resolve()
    data = load_json(path)
    _keys(data, SETTINGS_KEYS, "settings")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"settings: schema_version must be {SCHEMA_VERSION!r}")
    for key in ("settings_id", "catalogue", "area_basis", "sources"):
        if key not in data:
            raise ValueError(f"settings: missing field {key}")
    validate_run_id(data["settings_id"])
    base = path.parent
    select = data.get("select", "all")
    if select == "all":
        selection = None
    elif (isinstance(select, list) and select and all(isinstance(item, str) and item.strip() for item in select)
          and len(set(select)) == len(select)):
        selection = tuple(select)
    else:
        raise ValueError('settings.select must be "all" or a non-empty list of "KPI" or "KPI:variant" names')
    if data["area_basis"] not in AREA_BASES:
        raise ValueError(f"settings.area_basis must be one of {list(AREA_BASES)}")
    sources = data["sources"]
    _keys(sources, SOURCE_KEYS, "settings.sources")
    facts = sources.get("facts")
    facts_path = None if facts is None else _path(base, facts, "sources.facts")
    runs = sources.get("energy_runs", [])
    if not isinstance(runs, list):
        raise ValueError("sources.energy_runs must be a list")
    selections = tuple(_run(base, run, f"sources.energy_runs[{index}]") for index, run in enumerate(runs))
    ids = [run.run_id.casefold() for run in selections]
    if len(set(ids)) != len(ids):
        raise ValueError("sources.energy_runs: duplicate run_id")
    pairs = _pairs(sources.get("pairs", []), selections)
    from .inverse import parse_inverse_runs, parse_mv
    inverse_runs = parse_inverse_runs(sources.get("inverse_runs", []), base)
    mv = parse_mv(data.get("mv"))
    from .alignment import parse_alignments
    alignments = parse_alignments(sources.get("alignments", []), base)
    sensors = None if sources.get("sensors") is None else _existing_file(base, sources["sensors"], "sources.sensors")
    recorded = None if sources.get("recorded") is None else _existing_file(base, sources["recorded"],
                                                                            "sources.recorded")
    assessment = _assessment(base, sources.get("assessment"), selections)
    targets = None if data.get("targets") is None else _existing_file(base, data["targets"], "settings.targets")
    reference_areas = None if sources.get("reference_areas") is None else _existing_file(
        base, sources["reference_areas"], "sources.reference_areas")
    from .comfort import parse_comfort
    comfort = parse_comfort(data.get("comfort", {"enabled": False}), base)
    renewable = data.get("renewable_share")
    _renewable_share(renewable)
    renewable = renewable or {}
    factors = {}
    for key in FACTOR_SETTINGS:
        value = data.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not math.isfinite(value) or value < 0):
            raise ValueError(f"settings.{key} must be a non-negative number or null")
        factors[key] = value
    if "description" in data and not isinstance(data["description"], str):
        raise ValueError("settings.description must be text")
    return Settings(path, data, data["settings_id"], _path(base, data["catalogue"], "catalogue"), selection,
                    data["area_basis"], facts_path, selections, factors, pairs, recorded, assessment, targets,
                    tuple(renewable.get("methods", [])), tuple(renewable.get("ambient_heat_technologies", [])),
                    reference_areas, comfort, sensors, inverse_runs, mv, alignments)
