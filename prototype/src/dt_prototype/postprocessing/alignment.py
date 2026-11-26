"""Simulated against measured energy on the same boundary: ``dt-align`` and the ``gap`` KPI rule.

``dt-align --config <json> --output <new dir>`` joins the monthly results of one
energy run (one model and representation) with measured series and writes
``aligned_monthly.csv`` and ``manifest.json``. It computes no KPI.

Configuration (schema 1.0)::

    {"schema_version": "1.0", "alignment_id": "gap2023",
     "energy_run": {"results": "<energy run folder>", "model": "Monthly_SS",
                    "representation": "native_single_zone"},
     "measured": {"observations": "<csv>", "clock": {"convention": "civil", "timezone": "Europe/Rome"},
                  "series": {"<series_id>": {"source_type": "measured", "source_id": "...",
                                             "building_id": "...", "carrier": "electricity",
                                             "meter_boundary_id": "electricity_grid_import"}}}}

The observations use the interval contract of the inverse layer (``series_id,
interval_start, interval_end, energy_kWh``, optional ``quality``, ``split``,
``duration_h``); ``split`` is ignored here. Only ``valid`` intervals count.

Matching. A series is compared with the simulated column of its carrier and
meter boundary (``BOUNDARIES``). A series may name ``simulated_column``; it must
then be the column of the same boundary. A useful-demand column (zone or AHU
heating and cooling, DHW) against a meter is refused: useful demand is not what
a meter records. Each building may have one series per boundary.

Months. A measured interval belongs to the month of the clock's time zone that
contains it; an interval crossing a month boundary is refused (no prorating). A
month is aligned when its valid intervals cover every hour of that month. The
simulated months are those of the energy run (local standard time of its
weather file); with a civil or UTC clock the month boundaries differ by the
offset recorded in the manifest. The measured year must be the run's year.

KPI rule ``gap`` (``params.quantity``), on the aligned months of each building
and boundary (``coverage`` = aligned months / 12; status ``partial_year`` below
12, ``undefined_zero_denominator`` when the denominator is zero):

- ``energy_gap`` (E11): (sum simulated - sum measured) / sum simulated x 100;
- ``carbon_gap`` (C5): the same with carbon, summed over the building's import
  boundaries, each at the carbon factor of its carrier in the run's energy
  configuration (the same factor on both sides);
- ``cv_rmse`` and ``nmbe`` (E4 forward against measured): ASHRAE Guideline
  14-2023 Eq. 4-4 and 4-5 with residual = measured - simulated, mean of the
  measured months and p = 1, as the guideline sets for calibrated simulation.

The rows' ``basis`` is the series' ``source_type`` (measured or simulated).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from dt_prototype import __version__
from dt_prototype.common.json_io import load_json
from dt_prototype.common.output_paths import validate_run_id
from .tables import MissingInput, record

SCHEMA_VERSION = "1.0"
CONFIG_KEYS = {"schema_version", "alignment_id", "description", "energy_run", "measured"}
RUN_KEYS = {"results", "model", "representation"}
MEASURED_KEYS = {"observations", "clock", "series"}
SERIES_REQUIRED = {"source_type", "source_id", "building_id", "carrier", "meter_boundary_id"}
SERIES_OPTIONAL = {"scenario_id", "weather_id", "description", "simulated_column"}
SOURCE_TYPES = ("measured", "simulated")
# (carrier, meter boundary) -> column of energy_monthly.csv; import boundaries carry a carbon factor.
BOUNDARIES = {
    ("electricity", "electricity_grid_import"): "grid_import_kWh",
    ("electricity", "electricity_grid_export"): "grid_export_kWh",
    ("electricity", "electricity_gross_consumption"): "gross_electricity_kWh",
    ("electricity", "pv_generation"): "pv_generation_kWh",
    ("natural_gas", "natural_gas_import"): "imported_natural_gas_kWh",
    ("district_heat", "district_heat_import"): "imported_district_heat_kWh",
    ("other_fuel", "other_fuel_import"): "imported_other_fuel_kWh",
}
IMPORT_BOUNDARIES = {"electricity_grid_import", "natural_gas_import", "district_heat_import", "other_fuel_import"}
USEFUL_DEMAND = ("zone_heating_kWh", "ahu_heating_kWh", "zone_cooling_kWh", "ahu_cooling_kWh", "dhw_kWh",
                 "heating_kWh", "cooling_kWh")
ALIGNED_COLUMNS = ("alignment_id", "series_id", "building_id", "scenario_id", "carrier", "meter_boundary_id",
                   "source_type", "model", "representation", "simulated_column", "period", "simulated_kWh",
                   "measured_kWh", "measured_hours", "month_hours", "aligned", "carbon_factor_kgCO2e_per_kWh")
GAP_QUANTITIES = ("energy_gap", "carbon_gap", "cv_rmse", "nmbe")
PARAMETER_COUNT = 1  # Guideline 14-2023, section 4.2.11.3: p = 1 for calibrated simulations
FILE = "aligned_monthly.csv"


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _keys(value, allowed, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"{label}: unknown fields {sorted(unknown)}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be non-empty text")
    return value


# --------------------------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------------------------- #
def load_config(path: str | Path) -> dict:
    from dt_prototype.Inverse_models.data import validate_clock
    path = Path(path).resolve()
    data = load_json(path)
    _keys(data, CONFIG_KEYS, "alignment")
    missing = {"schema_version", "alignment_id", "energy_run", "measured"} - set(data)
    if missing:
        raise ValueError(f"alignment: missing fields {sorted(missing)}")
    if data["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"alignment: schema_version must be {SCHEMA_VERSION!r}")
    validate_run_id(data["alignment_id"])
    run, measured = data["energy_run"], data["measured"]
    _keys(run, RUN_KEYS, "alignment.energy_run")
    _keys(measured, MEASURED_KEYS, "alignment.measured")
    if set(run) != RUN_KEYS or set(measured) != MEASURED_KEYS:
        raise ValueError(f"alignment: energy_run needs {sorted(RUN_KEYS)}, measured needs {sorted(MEASURED_KEYS)}")
    base = path.parent
    results = (base / _text(run["results"], "energy_run.results")).resolve()
    observations = (base / _text(measured["observations"], "measured.observations")).resolve()
    if not (results / "manifest.json").is_file() or not (results / "energy_monthly.csv").is_file():
        raise ValueError(f"energy_run.results: not an energy run folder: {results}")
    if not observations.is_file():
        raise ValueError(f"measured.observations: file not found: {observations}")
    series = measured["series"]
    if not isinstance(series, dict) or not series:
        raise ValueError("measured.series must be a non-empty object")
    boundaries = set()
    checked = {}
    for sid, meta in series.items():
        label = f"measured.series[{sid!r}]"
        _keys(meta, SERIES_REQUIRED | SERIES_OPTIONAL, label)
        if SERIES_REQUIRED - set(meta):
            raise ValueError(f"{label}: missing {sorted(SERIES_REQUIRED - set(meta))}")
        for key in meta:
            _text(meta[key], f"{label}.{key}")
        if meta["source_type"] not in SOURCE_TYPES:
            raise ValueError(f"{label}: source_type must be one of {list(SOURCE_TYPES)}")
        column = simulated_column(meta, label)
        key = (meta["building_id"], meta["carrier"], meta["meter_boundary_id"])
        if key in boundaries:
            raise ValueError(f"{label}: a second series for building {key[0]} on boundary {key[1]}|{key[2]}")
        boundaries.add(key)
        checked[sid] = dict(meta, simulated_column=column)
    return dict(path=path, alignment_id=data["alignment_id"], description=data.get("description", ""),
                results=results, model=_text(run["model"], "energy_run.model"),
                representation=_text(run["representation"], "energy_run.representation"),
                observations=observations, clock=validate_clock(measured["clock"]), series=checked)


def simulated_column(meta: dict, label: str = "series") -> str:
    """The simulated column for a measured series; useful demand against a meter is refused."""
    boundary = (meta["carrier"], meta["meter_boundary_id"])
    expected = BOUNDARIES.get(boundary)
    column = meta.get("simulated_column", expected)
    if column in USEFUL_DEMAND:
        raise ValueError(f"{label}: {column} is a useful demand and the series is a {boundary[0]} meter "
                         f"({boundary[1]}); useful demand and metered energy are not compared")
    if expected is None:
        raise ValueError(f"{label}: no simulated column for carrier {boundary[0]!r} and meter boundary "
                         f"{boundary[1]!r}; supported: {sorted('|'.join(key) for key in BOUNDARIES)}")
    if column != expected:
        raise ValueError(f"{label}: simulated_column {column!r} is not the {boundary[0]}|{boundary[1]} "
                         f"boundary (expected {expected!r})")
    return column


# --------------------------------------------------------------------------------------------- #
# Measured months
# --------------------------------------------------------------------------------------------- #
def measured_months(observations: Path, clock: dict, series: dict) -> pd.DataFrame:
    """Per series and month of the clock's time zone: valid energy, valid hours and month hours."""
    from dt_prototype.Inverse_models.data import csv, timestamps
    raw = csv(observations)
    required = {"series_id", "interval_start", "interval_end", "energy_kWh"}
    allowed = required | {"split", "quality", "duration_h"}
    if not required <= set(raw) or set(raw) - allowed:
        raise ValueError(f"{observations.name}: missing columns {sorted(required - set(raw))}, "
                         f"unknown columns {sorted(set(raw) - allowed)}")
    unknown = set(raw.series_id) - set(series)
    if unknown:
        raise ValueError(f"{observations.name}: series without metadata {sorted(unknown)}")
    absent = set(series) - set(raw.series_id)
    if absent:
        raise ValueError(f"{observations.name}: no rows for series {sorted(absent)}")
    start, end = timestamps(raw.interval_start, clock), timestamps(raw.interval_end, clock)
    quality = raw["quality"] if "quality" in raw else pd.Series("valid", index=raw.index)
    if not quality.isin({"valid", "missing", "excluded"}).all():
        raise ValueError(f"{observations.name}: quality must be valid, missing or excluded")
    text = raw.energy_kWh.astype(str).str.strip()
    energy = pd.to_numeric(text.where(text != "", None), errors="coerce")
    if (energy.isna() & (text != "")).any() or np.isinf(energy).any() or (energy < 0).any():
        raise ValueError(f"{observations.name}: energy_kWh must be a non-negative number or blank")
    valid = quality.eq("valid").to_numpy()
    if np.isnan(energy.to_numpy()[valid]).any():
        raise ValueError(f"{observations.name}: a valid interval needs energy_kWh")
    if (end <= start).any():
        raise ValueError(f"{observations.name}: interval_end must be after interval_start")
    zone = clock["timezone"]
    month_start = start.tz_localize(None).to_period("M").to_timestamp().tz_localize(zone)
    month_end = (start.tz_localize(None).to_period("M") + 1).to_timestamp().tz_localize(zone)
    if (end > month_end).any():
        row = int(np.flatnonzero(end > month_end)[0])
        raise ValueError(f"{observations.name}: interval {raw.interval_start[row]} to {raw.interval_end[row]} crosses "
                         f"a month boundary in {zone}; split it at the month boundary (no prorating is done)")
    frame = pd.DataFrame(dict(series_id=raw.series_id.to_numpy(), start=start, end=end,
                              period=start.tz_localize(None).strftime("%Y-%m"), energy=energy.to_numpy(),
                              hours=(end - start).total_seconds().to_numpy() / 3600.0, valid=valid,
                              month_hours=(month_end - month_start).total_seconds().to_numpy() / 3600.0))
    for sid, part in frame.groupby("series_id"):
        part = part.sort_values("start")
        if (part.start.iloc[1:].to_numpy() < part.end.iloc[:-1].to_numpy()).any():
            raise ValueError(f"{observations.name}: overlapping intervals in series {sid}")
    valid_rows = frame[frame.valid]
    months = (frame.groupby(["series_id", "period"]).month_hours.first().rename("month_hours").to_frame()
              .join(valid_rows.groupby(["series_id", "period"]).agg(measured_kWh=("energy", "sum"),
                                                                    measured_hours=("hours", "sum")))
              .reset_index())
    months["measured_hours"] = months.measured_hours.fillna(0.0)
    return months


# --------------------------------------------------------------------------------------------- #
# Alignment
# --------------------------------------------------------------------------------------------- #
def align(config: dict) -> tuple[pd.DataFrame, dict]:
    results = config["results"]
    manifest = load_json(results / "manifest.json")
    if manifest.get("status") != "complete":
        raise ValueError(f"energy run {results} is not complete")
    monthly = pd.read_csv(results / "energy_monthly.csv", dtype={"building_id": str, "period_id": str},
                          keep_default_na=False)
    monthly = monthly[(monthly.model == config["model"]) & (monthly.representation == config["representation"])]
    if monthly.empty:
        raise ValueError(f"energy run: no rows for model {config['model']!r} and representation "
                         f"{config['representation']!r}")
    years = sorted({period[:4] for period in monthly.period_id})
    if len(years) != 1:
        raise ValueError(f"energy run: one simulated year expected, found {years}")
    year = years[0]
    run_periods = [f"{year}-{month:02d}" for month in range(1, 13)]
    factors = _carbon_factors(results)
    measured = measured_months(config["observations"], config["clock"], config["series"])
    outside = measured[~measured.period.isin(run_periods)]
    if outside.shape[0] == measured.shape[0]:
        raise ValueError(f"measured data cover no month of the simulated year {year}")
    rows = []
    for sid, meta in config["series"].items():
        building = monthly[monthly.building_id == meta["building_id"]]
        if building.empty:
            raise ValueError(f"series {sid}: building {meta['building_id']!r} is not in the energy run")
        if sorted(building.period_id) != run_periods:
            raise ValueError(f"energy run: building {meta['building_id']} does not have twelve months of {year}")
        column = meta["simulated_column"]
        if column not in building:
            raise ValueError(f"energy run: column {column} is missing from energy_monthly.csv")
        scenario = next((case.get("scenario_id", "") for case in manifest.get("cases", [])
                         if str(case.get("building_id")) == meta["building_id"]), "")
        factor = factors.get(meta["carrier"]) if meta["meter_boundary_id"] in IMPORT_BOUNDARIES else None
        mine = measured[measured.series_id == sid].set_index("period")
        for item in building.sort_values("period_id").itertuples():
            period = item.period_id
            month = mine.loc[period] if period in mine.index else None
            month_hours = float(month.month_hours) if month is not None else _month_hours(period, config["clock"])
            hours = float(month.measured_hours) if month is not None else 0.0
            energy = float(month.measured_kWh) if month is not None and hours > 0 else math.nan
            rows.append(dict(alignment_id=config["alignment_id"], series_id=sid, building_id=meta["building_id"],
                             scenario_id=meta.get("scenario_id", scenario), carrier=meta["carrier"],
                             meter_boundary_id=meta["meter_boundary_id"], source_type=meta["source_type"],
                             model=config["model"], representation=config["representation"], simulated_column=column,
                             period=period, simulated_kWh=float(getattr(item, column)), measured_kWh=energy,
                             measured_hours=hours, month_hours=month_hours,
                             aligned=bool(abs(hours - month_hours) < 1e-9),
                             carbon_factor_kgCO2e_per_kWh=math.nan if factor is None else factor))
    table = pd.DataFrame(rows, columns=list(ALIGNED_COLUMNS))
    offsets = sorted({_offset_h(period, config["clock"]) for period in run_periods})
    details = dict(year=year, measured_months_outside_run_year=int(outside.shape[0]),
                   clock=config["clock"], clock_utc_offsets_h=offsets,
                   month_convention=("measured months in the clock's time zone; simulated months in local standard "
                                     "time of the run's weather file"),
                   carbon_factors_kgCO2e_per_kWh=factors)
    return table, details


def _month_hours(period: str, clock: dict) -> float:
    start = pd.Timestamp(f"{period}-01").tz_localize(clock["timezone"])
    end = (pd.Timestamp(f"{period}-01") + pd.offsets.MonthBegin(1)).tz_localize(clock["timezone"])
    return (end - start).total_seconds() / 3600.0


def _offset_h(period: str, clock: dict) -> float:
    return pd.Timestamp(f"{period}-15").tz_localize(clock["timezone"]).utcoffset().total_seconds() / 3600.0


def _carbon_factors(results: Path) -> dict:
    path = results / "energy_config_resolved.json"
    if not path.is_file():
        return {}
    carriers = load_json(path).get("carriers", {})
    return {name: float(value["carbon_kgCO2e_per_kWh"]) for name, value in carriers.items()
            if isinstance(value, dict) and isinstance(value.get("carbon_kgCO2e_per_kWh"), (int, float))}


def write_alignment(config_path: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    config = load_config(config_path)
    table, details = align(config)
    output.mkdir(parents=True)
    table.assign(**{name: table[name].map(_format) for name in
                    ("simulated_kWh", "measured_kWh", "measured_hours", "month_hours",
                     "carbon_factor_kgCO2e_per_kWh")},
                 aligned=table.aligned.map({True: "true", False: "false"})).to_csv(output / FILE, index=False)
    results = config["results"]
    inputs = [config["path"], results / "manifest.json", results / "energy_monthly.csv", config["observations"]]
    if (results / "energy_config_resolved.json").is_file():
        inputs.append(results / "energy_config_resolved.json")
    manifest = dict(schema_version=SCHEMA_VERSION, status="complete", tool="dt-align", version=__version__,
                    timestamp_utc=datetime.now(timezone.utc).isoformat(), command=command,
                    alignment_id=config["alignment_id"], description=config["description"],
                    energy_run=dict(results=str(results), model=config["model"],
                                    representation=config["representation"]),
                    series=config["series"], input_hashes={str(path): _sha256(path) for path in inputs},
                    aligned_months=int(table.aligned.sum()), rows=int(len(table)), **details,
                    output_hashes={FILE: _sha256(output / FILE)})
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


def _format(value) -> str:
    value = float(value)
    return "" if math.isnan(value) else repr(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Align a forward energy run with measured energy, month by month")
    parser.add_argument("--config", type=Path, required=True, help="Alignment configuration JSON (schema 1.0)")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-align", *argv]
    out = write_alignment(args.config, args.output, command)
    print(f"Alignment written: {out / FILE}")
    return 0


# --------------------------------------------------------------------------------------------- #
# KPI side: sources.alignments and the gap rule
# --------------------------------------------------------------------------------------------- #
@dataclass(frozen=True)
class AlignmentSelection:
    run_id: str
    results: Path


@dataclass
class Alignment:
    selection: AlignmentSelection
    table: pd.DataFrame
    manifest: dict
    hashes: dict


def parse_alignments(value, base: Path) -> tuple[AlignmentSelection, ...]:
    if not isinstance(value, list):
        raise ValueError("sources.alignments must be a list")
    selections = []
    for index, item in enumerate(value):
        label = f"sources.alignments[{index}]"
        if not isinstance(item, dict) or set(item) != {"run_id", "results"}:
            raise ValueError(f"{label}: needs exactly run_id and results")
        validate_run_id(item["run_id"])
        selections.append(AlignmentSelection(item["run_id"], (base / _text(item["results"], f"{label}.results")).resolve()))
    ids = [item.run_id for item in selections]
    if len(set(ids)) != len(ids):
        raise ValueError("sources.alignments: duplicate run_id")
    return tuple(selections)


def read_alignment(selection: AlignmentSelection) -> Alignment:
    folder = selection.results
    manifest_path, table_path = folder / "manifest.json", folder / FILE
    if not manifest_path.is_file() or not table_path.is_file():
        raise ValueError(f"alignment {selection.run_id}: not a dt-align folder: {folder}")
    manifest = load_json(manifest_path)
    if manifest.get("status") != "complete" or manifest.get("tool") != "dt-align":
        raise ValueError(f"alignment {selection.run_id}: the dt-align run is not complete")
    if manifest.get("output_hashes", {}).get(FILE) != _sha256(table_path):
        raise ValueError(f"alignment {selection.run_id}: {FILE} differs from the hash in its manifest")
    text = {name: str for name in ("alignment_id", "series_id", "building_id", "scenario_id", "carrier",
                                   "meter_boundary_id", "source_type", "model", "representation",
                                   "simulated_column", "period", "aligned")}
    table = pd.read_csv(table_path, dtype=text, keep_default_na=False, float_precision="round_trip")
    if tuple(table.columns) != ALIGNED_COLUMNS:
        raise ValueError(f"alignment {selection.run_id}: unexpected columns in {FILE}")
    for name in ("simulated_kWh", "measured_kWh", "measured_hours", "month_hours", "carbon_factor_kgCO2e_per_kWh"):
        table[name] = pd.to_numeric(table[name].replace("", np.nan))
    table["aligned"] = table.aligned.map({"true": True, "false": False})
    return Alignment(selection, table, manifest, {str(manifest_path): _sha256(manifest_path),
                                                  str(table_path): _sha256(table_path)})


def _gap(simulated: float, measured: float) -> tuple[float, str]:
    if simulated == 0:
        return math.nan, "undefined_zero_denominator"
    return (simulated - measured) / simulated * 100.0, "complete"


def calibration_metrics(measured, simulated, parameter_count: int = PARAMETER_COUNT) -> dict:
    """Guideline 14-2023 Eq. 4-4 (CV(RMSE)) and 4-5 (NMBE) in percent; residual = measured - simulated."""
    measured, simulated = np.asarray(measured, dtype=float), np.asarray(simulated, dtype=float)
    n = len(measured)
    dof = n - parameter_count
    mean = float(measured.mean()) if n else math.nan
    if dof <= 0 or not mean:
        return dict(n=n, cv_rmse=math.nan, nmbe=math.nan, mean_measured=mean)
    residual = measured - simulated
    return dict(n=n, mean_measured=mean, cv_rmse=float(np.sqrt(np.sum(residual ** 2) / dof) / mean * 100.0),
                nmbe=float(np.sum(residual) / (dof * mean) * 100.0))


def gap_rows(row, ctx) -> list[dict]:
    if not ctx.alignments:
        raise MissingInput("no alignments in sources.alignments")
    quantity = row.params["quantity"]
    records = []
    for alignment in ctx.alignments.values():
        table = alignment.table
        year = str(alignment.manifest.get("year", ""))
        identity = lambda part, **extra: dict(  # noqa: E731
            building_id=part.building_id.iloc[0], scenario_id=part.scenario_id.iloc[0],
            basis="|".join(sorted(part.source_type.unique())), model=part.model.iloc[0],
            representation=part.representation.iloc[0], resolution="monthly", period=year,
            source_run_id=alignment.selection.run_id, **extra)
        if quantity == "carbon_gap":
            for building, part in table[table.carbon_factor_kgCO2e_per_kWh.notna()].groupby("building_id", sort=True):
                aligned = part[part.aligned]
                simulated = float((aligned.simulated_kWh * aligned.carbon_factor_kgCO2e_per_kWh).sum())
                measured = float((aligned.measured_kWh * aligned.carbon_factor_kgCO2e_per_kWh).sum())
                value, status = _gap(simulated, measured) if len(aligned) else (math.nan, "no_aligned_month")
                coverage = len(aligned) / len(part)
                if status == "complete" and coverage < 1:
                    status = "partial_year"
                boundary = "+".join(sorted(set(part.carrier + "|" + part.meter_boundary_id)))
                records.append(record(row, "building", row.unit, value, status, coverage=coverage,
                                      **identity(part, boundary_id=boundary)))
            continue
        for _, part in table.groupby(["building_id", "carrier", "meter_boundary_id"], sort=True):
            aligned = part[part.aligned]
            coverage = len(aligned) / len(part)
            if quantity == "energy_gap":
                value, status = (_gap(float(aligned.simulated_kWh.sum()), float(aligned.measured_kWh.sum()))
                                 if len(aligned) else (math.nan, "no_aligned_month"))
            else:
                metrics = calibration_metrics(aligned.measured_kWh, aligned.simulated_kWh)
                value = metrics[quantity]
                status = "complete" if np.isfinite(value) else "undefined_too_few_months"
            if status == "complete" and coverage < 1:
                status = "partial_year"
            boundary = f"{part.carrier.iloc[0]}|{part.meter_boundary_id.iloc[0]}"
            records.append(record(row, "building", row.unit, value, status, coverage=coverage,
                                  **identity(part, boundary_id=boundary)))
    return records


if __name__ == "__main__":
    raise SystemExit(main())
