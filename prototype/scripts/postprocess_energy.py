"""Explicit annual grid-import intensity and paired scenario savings from exports.

No solver is invoked. Selection, area basis, complete-year support and matching
physical boundaries are checked before writing a new result directory.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dt_prototype.common.json_io import load_json
from dt_prototype.common.output_paths import validate_run_id
from dt_prototype.preparation import hash_file, strict_keys, write_json

BOUNDARY = "electricity_grid_import"
IDENTITY = ["building_id", "model", "representation", "resolution", "year"]


def annual_import(frame):
    """Reject missing/duplicate months or mixed alternatives, then sum kWh."""
    required = {"building_id", "model", "representation", "resolution", "period_id", "grid_import_kWh"}
    if frame.empty or required - set(frame):
        raise ValueError("Energy table is empty or missing required columns")
    frame = frame[list(required)].copy()
    for column in required - {"grid_import_kWh"}:
        if frame[column].isna().any() or not frame[column].map(lambda x: isinstance(x, str) and bool(x.strip())).all():
            raise ValueError(f"{column}: nonempty text required")
    if not frame.period_id.str.fullmatch(r"\d{4}-(0[1-9]|1[0-2])").all():
        raise ValueError("period_id must be YYYY-MM")
    if not frame.resolution.isin(["dynamic", "monthly"]).all():
        raise ValueError("Unsupported source resolution")
    energy = frame.grid_import_kWh
    if (not pd.api.types.is_numeric_dtype(energy) or pd.api.types.is_bool_dtype(energy)
            or not np.isfinite(energy).all() or (energy < 0).any()):
        raise ValueError("Grid import must be finite nonnegative kWh")
    # No hidden summing of solver/representation alternatives for one building.
    if frame.duplicated(["building_id", "period_id"]).any():
        raise ValueError("Duplicate building-month or multiple model/representation alternatives")
    frame["year"] = frame.period_id.str[:4]
    for _, group in frame.groupby(["building_id", "year"]):
        if (len(group) != 12 or set(group.period_id.str[-2:]) != {f"{m:02d}" for m in range(1, 13)}
                or any(group[c].nunique() != 1 for c in ("model", "representation", "resolution"))):
            raise ValueError("Each building-year must contain 12 months of one model/representation/resolution")
    annual = frame.groupby(IDENTITY, as_index=False, sort=True).grid_import_kWh.sum()
    if not np.isfinite(annual.grid_import_kWh).all():
        raise ValueError("Annual energy overflow")
    return annual


def attach_areas(annual, areas):
    """Join reviewed conditioned net floor areas; never average building ratios."""
    if set(areas) != {"building_id", "floor_area_m2"} or areas.empty:
        raise ValueError("Area table requires building_id,floor_area_m2 only")
    if (areas.building_id.isna().any() or areas.building_id.duplicated().any()
            or not areas.building_id.map(lambda x: isinstance(x, str) and bool(x.strip())).all()):
        raise ValueError("Area IDs must be unique nonempty text")
    values = areas.floor_area_m2
    if (not pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values)
            or not np.isfinite(values).all() or (values <= 0).any()):
        raise ValueError("Floor areas must be finite positive m2")
    result = annual.merge(areas, on="building_id", how="left", validate="many_to_one")
    if result.floor_area_m2.isna().any():
        raise ValueError("Missing floor area for a selected building")
    return result


def _records(annual, run):
    records = []
    def add(scope, bid, year, model, representation, resolution, energy, area):
        common = dict(source_run_id=run["run_id"], scenario_id=run["scenario_id"], sample_id=run.get("sample_id", ""),
                      baseline_run_id="", scope=scope, building_id=bid, year=str(year), model=model,
                      representation=representation, resolution=resolution, boundary_id=BOUNDARY,
                      coverage=1.0, status="complete")
        records.extend([
            dict(**common, kpi_id="grid_import", value=float(energy), unit="kWh"),
            dict(**common, kpi_id="grid_import_intensity", value=float(energy / area), unit="kWh/m2"),
        ])
    for row in annual.itertuples(index=False):
        add("building", row.building_id, row.year, row.model, row.representation, row.resolution,
            row.grid_import_kWh, row.floor_area_m2)
    for year, group in annual.groupby("year"):
        if group.model.nunique() != 1 or group.resolution.nunique() != 1:
            raise ValueError("A portfolio KPI requires one model and resolution")
        representation = "|".join(sorted(group.representation.unique()))
        add("portfolio", "", year, group.model.iloc[0], representation, group.resolution.iloc[0],
            group.grid_import_kWh.sum(), group.floor_area_m2.sum())
    return records


def paired_savings(baseline, alternative, baseline_run, alternative_run):
    """Pair identical building/model/year support; negative savings are retained."""
    if baseline_run.get("sample_id", "") != alternative_run.get("sample_id", ""):
        raise ValueError("Paired scenarios must use the same sample_id")
    a = baseline.set_index(IDENTITY).sort_index()
    b = alternative.set_index(IDENTITY).sort_index()
    if not a.index.equals(b.index) or not np.array_equal(a.floor_area_m2, b.floor_area_m2):
        raise ValueError("Savings require identical buildings, periods, models, representations, resolution and area basis")
    records = []
    def add(scope, bid, year, model, representation, resolution, before, after):
        saving = float(before - after)
        common = dict(source_run_id=alternative_run["run_id"], baseline_run_id=baseline_run["run_id"],
                      scenario_id=alternative_run["scenario_id"], sample_id=alternative_run.get("sample_id", ""),
                      scope=scope, building_id=bid, year=str(year), model=model, representation=representation,
                      resolution=resolution, boundary_id=BOUNDARY, coverage=1.0)
        records.extend([
            dict(**common, kpi_id="grid_import_savings", value=saving, unit="kWh", status="complete"),
            dict(**common, kpi_id="grid_import_savings_pct", value=100 * saving / before if before > 0 else None,
                 unit="%", status="complete" if before > 0 else "undefined_zero_baseline"),
        ])
    for key, row in a.iterrows():
        bid, model, representation, resolution, year = key
        add("building", bid, year, model, representation, resolution, row.grid_import_kWh, b.loc[key, "grid_import_kWh"])
    for year in sorted(baseline.year.unique()):
        aa, bb = baseline[baseline.year == year], alternative[alternative.year == year]
        add("portfolio", "", year, aa.model.iloc[0], "|".join(sorted(aa.representation.unique())),
            aa.resolution.iloc[0], aa.grid_import_kWh.sum(), bb.grid_import_kWh.sum())
    return records


def postprocess(configuration, output):
    source, out = Path(configuration).resolve(), Path(output).resolve()
    source_hash = hash_file(source)
    criteria = load_json(source)
    strict_keys(criteria, {"schema_version", "criteria_id", "description", "area_basis", "floor_areas", "runs", "pairs"}, "criteria")
    if criteria.get("schema_version") != "1.0" or criteria.get("area_basis") != "conditioned_net_floor_area_m2":
        raise ValueError("Require schema_version 1.0 and explicit conditioned_net_floor_area_m2 basis")
    validate_run_id(criteria.get("criteria_id"))
    if not isinstance(criteria.get("floor_areas"), str) or not criteria["floor_areas"].strip():
        raise ValueError("floor_areas must be a CSV path")
    area_path = (source.parent / criteria["floor_areas"]).resolve()
    hashes = {str(source): source_hash, str(area_path): hash_file(area_path)}
    areas = pd.read_csv(area_path, dtype={"building_id": str}, keep_default_na=False)
    runs = criteria.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ValueError("runs must be nonempty")
    selected, manifests, definitions, records = {}, {}, {}, []
    for run in runs:
        strict_keys(run, {"run_id", "scenario_id", "sample_id", "results", "model", "representations"}, "run selection")
        for key in ("run_id", "scenario_id"):
            validate_run_id(run.get(key))
        if "sample_id" in run:
            validate_run_id(run["sample_id"])
        rid = run["run_id"]
        if rid.casefold() in {key.casefold() for key in selected}:
            raise ValueError("Duplicate source run ID")
        reps = run.get("representations")
        if (not isinstance(reps, list) or not reps or any(not isinstance(v, str) or not v.strip() for v in reps)
                or len(set(reps)) != len(reps) or not isinstance(run.get("model"), str) or not run["model"].strip()
                or not isinstance(run.get("results"), str) or not run["results"].strip()):
            raise ValueError("Select results, model and nonempty unique representations explicitly")
        folder = (source.parent / run["results"]).resolve()
        manifest_path, table = folder / "manifest.json", folder / "energy_monthly.csv"
        for path in (manifest_path, table):
            hashes[str(path)] = hash_file(path)
        manifest = load_json(manifest_path)
        if manifest.get("status") != "complete" or not manifest.get("thermal_boundary"):
            raise ValueError("Require a complete shared-energy run with a declared thermal boundary")
        frame = pd.read_csv(table, dtype={"building_id": str, "period_id": str}, keep_default_na=False)
        if not {"model", "representation"} <= set(frame):
            raise ValueError("Missing model/representation in energy table")
        frame = frame[frame.model.eq(run["model"]) & frame.representation.isin(reps)]
        cases = manifest.get("cases", [])
        expected = {c["building_id"] for c in cases if c.get("model") == run["model"] and c.get("representation") in reps}
        if not expected or set(frame.building_id) != expected:
            raise ValueError("Selected building coverage disagrees with the source manifest cases")
        annual = attach_areas(annual_import(frame), areas)
        records.extend(_records(annual, run))
        selected[rid], manifests[rid], definitions[rid] = annual, manifest, run
    pairs = criteria.get("pairs", [])
    if not isinstance(pairs, list):
        raise ValueError("pairs must be a list")
    seen = set()
    for pair in pairs:
        strict_keys(pair, {"baseline", "alternative"}, "pair")
        if set(pair) != {"baseline", "alternative"}:
            raise ValueError("pairs require baseline and alternative run IDs")
        a, b = pair["baseline"], pair["alternative"]
        if a not in selected or b not in selected or a == b or (a, b) in seen:
            raise ValueError("Unknown, repeated or identical run pair")
        seen.add((a, b))
        left, right = manifests[a], manifests[b]
        for key in ("thermal_boundary", "excluded_services"):
            if key not in left or key not in right or left[key] != right[key]:
                raise ValueError(f"Paired source boundaries differ or are missing: {key}")
        weather_a = left.get("input_hashes", {}).get("weather_epw")
        weather_b = right.get("input_hashes", {}).get("weather_epw")
        if not weather_a or weather_a != weather_b:
            raise ValueError("Paired scenarios require identical weather inputs; no automatic normalisation")
        records.extend(paired_savings(selected[a], selected[b], definitions[a], definitions[b]))
    if any(hash_file(path) != expected for path, expected in hashes.items()):
        raise ValueError("Post-processing sources changed during reading")
    out.mkdir(parents=True, exist_ok=False)
    result = pd.DataFrame(records)
    if not np.isfinite(result.value.dropna()).all():
        raise ValueError("Nonfinite KPI value; check source magnitudes and areas")
    result.to_csv(out / "kpis.csv", index=False)
    write_json(out / "criteria.json", criteria)
    write_json(out / "postprocessing.json", dict(
        schema_version="1.0", status="complete", criteria_id=criteria["criteria_id"], area_basis=criteria["area_basis"],
        boundary_id=BOUNDARY, source_hashes=hashes, script_sha256=hash_file(__file__),
        source_energy_config_sha256={rid: m.get("energy_config_sha256") for rid, m in manifests.items()},
        selection=criteria["runs"], pairs=pairs, rows=len(result),
        missing_data_policy="Reject incomplete building-years and missing areas; undefined zero-baseline percentage stays blank",
        savings_convention="baseline_minus_alternative; no weather normalisation or M&V qualification implied",
        output_hashes={p.name: hash_file(p) for p in out.iterdir() if p.is_file()}))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--criteria", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    print(f"Post-processing complete: {postprocess(args.criteria, args.output)}")


if __name__ == "__main__":
    main()
