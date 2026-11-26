"""Sequential forward studies: explicit CSV rows, pinned inputs and resumable jobs."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from .common.json_io import load_json
from .common.output_paths import validate_run_id
from .common.solvers import ENGINE_CHOICES, RC_MODELS, DIAGNOSTICS, comparison_selections
from .preparation import (load_setup, prepare_setup, dependencies, write_json,
                          hash_file, strict_keys)

ENGINES = frozenset(ENGINE_CHOICES)
SELECTORS = {"engine", "model", "zone_mode", "vb_solar", "utilisation", "eta_heating",
             "eta_cooling", "attenuation_heating", "attenuation_cooling", "diagnostics"}
NUMBERS = {"wwr", "infiltration_ach", "heating_setpoint_C", "cooling_setpoint_C",
           "pv_roof_fraction", "solar_thermal_roof_fraction", "footprint_area_m2", "aspect_ratio",
           "storey_height_m", "orientation_deg", "net_floor_coeff",
           "wing_width_fraction", "wing_depth_fraction",
           # scale overrides (WP-C2, common/input_scaling.py)
           "opaque_u_scale", "window_u_scale", "electric_gains_scale", "dhw_scale", "heating_generation_scale",
           "ventilation_flow_scale", "ahu_heat_recovery_eff"}
INTEGERS = {"zone_count", "calendar_year", "time_steps_per_hour", "n_floors"}
ASSIGNMENTS = {"end_use", "lower_end_use", "middle_end_use", "upper_end_use"}
HEADERS = {"run_id", "profile_id", "enabled", "input_mode", "dataset_id", "weather_id", "shape",
           "system_profile_id", "envelope_id", "compare_to", "scenario_id", "sample_id", "seed"} | SELECTORS | NUMBERS | INTEGERS | ASSIGNMENTS


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def load_study(path):
    path = Path(path).resolve()
    cfg = load_json(path)
    strict_keys(cfg, {"schema_version", "description", "runs_csv", "profiles", "weather",
                      "datasets", "system_profiles", "stop_on_error"}, "study")
    if cfg.get("schema_version") != "1.0" or not isinstance(cfg.get("profiles"), dict) or not cfg["profiles"]:
        raise ValueError("study requires schema_version 1.0 and nonempty profiles")
    if type(cfg.get("stop_on_error", False)) is not bool:
        raise ValueError("stop_on_error must be boolean")
    source = (path.parent / cfg["runs_csv"]).resolve()
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if (not {"run_id", "profile_id"} <= set(headers) or len(headers) != len(set(headers))
                or set(headers) - HEADERS):
            raise ValueError("runs CSV requires unique supported columns including run_id and profile_id")
        rows = []
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"CSV row {reader.line_num} has the wrong width")
            row = {k: v.strip() for k, v in row.items()}
            validate_run_id(row["run_id"])
            if row.get("enabled", "").lower() not in ("", "true", "false", "1", "0"):
                raise ValueError("enabled must be true/false or 1/0")
            if row["profile_id"] not in cfg["profiles"]:
                raise ValueError(f"Unknown profile_id {row['profile_id']!r}")
            rows.append(row)
    if not rows or len({r["run_id"].casefold() for r in rows}) != len(rows):
        raise ValueError("runs CSV must be nonempty with case-insensitively unique run_id values")
    seen = set()
    for row in rows:
        if row.get("compare_to") and row["compare_to"] not in seen:
            raise ValueError("compare_to must name a preceding row")
        seen.add(row["run_id"])
    return path, cfg, source, rows


def resolve_job(path, cfg, row):
    profile = cfg["profiles"][row["profile_id"]]
    strict_keys(profile, {"setup", "workflow"} | SELECTORS, "profile")
    setup_path = (path.parent / profile["setup"]).resolve()
    setup = load_setup(setup_path)
    overrides = {}
    for key in NUMBERS | INTEGERS:
        if row.get(key):
            overrides[key] = int(row[key]) if key in INTEGERS else float(row[key])
    for key in ASSIGNMENTS:
        if row.get(key):
            overrides[key] = row[key]
    if row.get("shape"):
        overrides["shape"] = row["shape"]
    if row.get("envelope_id"):
        overrides["envelope"] = row["envelope_id"]
    if row.get("input_mode"):
        overrides["geometry_format"] = row["input_mode"]
    if row.get("weather_id"):
        overrides["weather_epw"] = str((path.parent / cfg.get("weather", {})[row["weather_id"]]).resolve())
    if row.get("dataset_id"):
        data = cfg.get("datasets", {})[row["dataset_id"]]
        strict_keys(data, {"geometry", "geometry_format"}, "dataset")
        overrides["geometry"] = str((path.parent / data["geometry"]).resolve())
        overrides.setdefault("geometry_format", data["geometry_format"])
        # A dataset selection replaces the parametric recipe; it is not ignored.
        setup.pop("building", None)
    if row.get("system_profile_id"):
        system = cfg.get("system_profiles", {})[row["system_profile_id"]]
        strict_keys(system, {"energy_config", "heating_system", "cooling_system"}, "system profile")
        if set(system) != {"energy_config", "heating_system", "cooling_system"}:
            raise ValueError("system profile must declare energy_config, heating_system and cooling_system")
        overrides.update(system)
        overrides["energy_config"] = str((path.parent / system["energy_config"]).resolve())
    options = {k: row.get(k) or profile.get(k) for k in SELECTORS}
    options["engine"] = options.get("engine") or "Monthly_SS"
    options["zone_mode"] = options.get("zone_mode") or "sum"
    options["vb_solar"] = options.get("vb_solar") or "direct"
    options["utilisation"] = options.get("utilisation") or "monthly_balance"
    options["diagnostics"] = options.get("diagnostics") or "full"
    if options["diagnostics"] not in DIAGNOSTICS:
        raise ValueError("diagnostics must be full or core")
    if options["engine"] not in ENGINES or options["zone_mode"] not in ("sum", "collapsed", "both"):
        raise ValueError("Invalid engine or zone_mode")
    if options.get("model") and (options["engine"] != "Dynamic_RC" or options["model"] not in RC_MODELS):
        raise ValueError("model is only valid for engine=Dynamic_RC (5R1C or 7R2C)")
    if options["vb_solar"] not in ("direct", "temperature_linear"):
        raise ValueError("Invalid vb_solar")
    from .Monthly_SS_VBDD import VBOptions
    vb = {}
    for key in ("utilisation", "eta_heating", "eta_cooling", "attenuation_heating", "attenuation_cooling"):
        if options.get(key) is not None:
            vb[key] = options[key] if key == "utilisation" else float(options[key])
    vb = VBOptions(**vb)
    if options["engine"] != "Monthly_SS_VBDD" and (vb != VBOptions() or options["vb_solar"] != "direct"):
        raise ValueError("VBDD overrides require engine=Monthly_SS_VBDD; all uses its documented comparison variants")
    from dataclasses import asdict
    options.update(asdict(vb))
    workflow = profile.get("workflow", "energy")
    if workflow not in ("energy", "thermal"):
        raise ValueError("workflow must be energy or thermal")
    if workflow == "thermal" and options["diagnostics"] != "full":
        raise ValueError("diagnostics=core applies only to energy workflows")
    if workflow == "thermal" and setup.get("pipeline_template"):
        raise ValueError("pipeline_template is only used by energy workflows")
    dep = dependencies(setup, overrides)
    dep[str(setup_path)] = hash_file(setup_path)
    code = {str(p.relative_to(Path(__file__).parent)): hash_file(p) for p in Path(__file__).parent.rglob("*.py")}
    recipe = dict(setup=setup, overrides=overrides, options=options, workflow=workflow,
                  row=row, dependencies=dep, code_hashes=code)
    return recipe, digest(recipe)


def _thermal(project_path, output, options):
    """Use existing common solver adapters, without any carrier calculation."""
    import pandas as pd
    from .common.project import ProjectInputs
    from .Energy_carriers.adapters import solve_cases
    from .Monthly_SS_VBDD import VBOptions
    project = ProjectInputs.load(project_path)
    district = project.preprocess()
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    specs = [(options["engine"], options.get("model"))]
    if options["engine"] == "all":
        specs = [(s.engine, s.model) for s in comparison_selections(energy=False)]
    vb = VBOptions(**{k: options[k] for k in ("utilisation", "eta_heating", "eta_cooling", "attenuation_heating", "attenuation_cooling")})
    for i, b in enumerate(district.buildings):
        for family, model in specs:
            dynamic = dict(project.configuration["dynamic"])
            if model:
                dynamic["model"] = model
            for case in solve_cases(b, district.weather, project.configuration["operating"], family,
                    output / f"b{i}" / (family + (model or "")), dynamic_options=dynamic,
                    zone_mode=options["zone_mode"], vb_solar=options["vb_solar"], vb_options=vb):
                frame = case.total().drop(columns="time").groupby("period_id", as_index=False).sum()
                rows.append(frame.assign(building_id=str(b.geometry.building_id), model=case.name,
                                         representation=case.representation, resolution=case.resolution))
    monthly = pd.concat(rows, ignore_index=True)
    monthly.to_csv(output / "monthly.csv", index=False)
    columns = [c for c in monthly if c.endswith("_kWh")]
    monthly.assign(year=monthly.period_id.str[:4]).groupby(
        ["building_id", "model", "representation", "resolution", "year"], as_index=False)[columns].sum().to_csv(output / "annual.csv", index=False)
    write_json(output / "manifest.json", {"status": "complete", "input_hashes": project.hashes(), "options": options})


def execute_job(recipe, attempt, prepare_only=False):
    from .validation import preflight
    prepared = prepare_setup(recipe["setup"], attempt / "inputs", recipe["overrides"])
    options = recipe["options"]
    if recipe["workflow"] == "energy":
        from .pipeline import run_pipeline
        pipeline = load_json(prepared / "pipeline.json")
        pipeline["energy"] = {"mode": "run", "engine": options["engine"], "zone_mode": options["zone_mode"],
            "diagnostics": options["diagnostics"],
            "vb_solar": options["vb_solar"], "vb_options": {k: options[k] for k in
                ("utilisation", "eta_heating", "eta_cooling", "attenuation_heating", "attenuation_cooling")}}
        if options.get("model"):
            pipeline["energy"]["model"] = options["model"]
        write_json(prepared / "pipeline.json", pipeline)
        configuration, kind = prepared / "pipeline.json", "pipeline"
    else:
        configuration, kind = prepared / "project.json", "project"
    result = preflight(configuration, kind)
    write_json(attempt / "preflight.json", result)
    if result["status"] != "passed":
        raise ValueError("Input preflight failed; see preflight.json")
    if prepare_only:
        return "prepared", None
    if recipe["workflow"] == "energy":
        run_pipeline(configuration, attempt / "result")
        status = load_json(attempt / "result/manifest.json")["status"]
        return status, str(attempt / "result/energy")
    _thermal(configuration, attempt / "result", options)
    return "complete", str(attempt / "result")


def output_hashes(directory):
    directory = Path(directory)
    return {str(p.relative_to(directory)): hash_file(p) for p in sorted(directory.rglob("*")) if p.is_file()}


def collect_results(out, jobs):
    import pandas as pd
    for period in ("monthly", "annual"):
        frames = []
        for job in jobs.values():
            if job["state"] != "complete" or not job.get("results"):
                continue
            directory = Path(job["results"])
            file = directory / (f"energy_{period}.csv" if (directory / "energy_monthly.csv").exists() else f"{period}.csv")
            frame = pd.read_csv(file, dtype={"building_id": str})
            metadata = {f"study_{k}": v for k, v in job["row"].items()}
            frames.append(frame.assign(**metadata))
        dest = out / f"{period}.csv"
        if frames:
            pd.concat(frames, ignore_index=True).to_csv(dest, index=False)
        elif dest.exists():
            # Replace only this study's own aggregate; never leave stale results.
            dest.write_text("", encoding="utf-8")


def compare_jobs(jobs):
    """Check declared same-method route pairs; method/zone changes are not equality tests."""
    import numpy as np
    import pandas as pd
    checks = []
    for job in jobs.values():
        if job["state"] == "disabled":
            continue
        ref = job["row"].get("compare_to")
        if not ref:
            continue
        check = {"run_id": job["row"]["run_id"], "reference_run_id": ref, "status": "failed"}
        try:
            reference = jobs[ref]
            if job["state"] != "complete" or reference["state"] != "complete":
                raise ValueError("Both compared runs must complete")
            maximum = 0.0
            for period in ("monthly", "annual"):
                frames = []
                for j in (reference, job):
                    folder = Path(j["results"])
                    file = folder / f"energy_{period}.csv"
                    if not file.exists():
                        file = folder / f"{period}.csv"
                    frames.append(pd.read_csv(file, dtype={"building_id": str}))
                left, right = frames
                keys = ["building_id", "model", "representation", "resolution", "period_id" if period == "monthly" else "year"]
                if set(left.columns) != set(right.columns) or any(f.duplicated(keys).any() for f in frames):
                    raise ValueError("Comparison schema mismatch or duplicate result identities")
                left, right = [f.sort_values(keys).reset_index(drop=True) for f in frames]
                if not left[keys].equals(right[keys]):
                    raise ValueError("Comparison result identities differ")
                for key in left:
                    if pd.api.types.is_numeric_dtype(left[key]) and pd.api.types.is_numeric_dtype(right[key]):
                        a, b = left[key].to_numpy(float), right[key].to_numpy(float)
                        if not np.array_equal(np.isnan(a), np.isnan(b)) or np.isinf(a).any() or np.isinf(b).any():
                            raise ValueError(f"Invalid or differing missing values: {key}")
                        mask = np.isfinite(a)
                        delta = np.abs(a[mask] - b[mask])
                        if (delta > 1e-6 + 1e-9 * np.abs(a[mask])).any():
                            raise ValueError(f"Numeric mismatch: {period}/{key}")
                        maximum = max(maximum, float(delta.max(initial=0)))
                    elif not left[key].fillna("").equals(right[key].fillna("")):
                        raise ValueError(f"Category mismatch: {key}")
            check.update(status="passed", max_abs_difference=maximum)
        except Exception as error:
            check["error"] = f"{type(error).__name__}: {error}"
        checks.append(check)
    return checks


def run_study(configuration, output, *, resume=False, prepare_only=False):
    path, cfg, source, rows = load_study(configuration)
    out = Path(output).resolve()
    # Existing solver case/mapping names are deliberately descriptive. Nested
    # study attempts otherwise exceed Win32 MAX_PATH in normal checkout paths.
    # Keep those public result names intact and use Windows' native long paths.
    if os.name == "nt" and not str(out).startswith("\\\\?\\"):
        out = Path("\\\\?\\UNC\\" + str(out)[2:] if str(out).startswith("\\\\") else "\\\\?\\" + str(out))
    previous = {}
    if out.exists():
        if not resume:
            raise FileExistsError(f"Refusing to overwrite {out}; use --resume for this study")
        old = load_json(out / "manifest.json")
        if old.get("application") != "DT sequential study" or old.get("configuration") != str(path):
            raise ValueError("Resume requires the same study configuration path and a study manifest")
        previous = old["jobs"]
    else:
        out.mkdir(parents=True)
    manifest = {"application": "DT sequential study", "schema_version": "1.0", "configuration": str(path),
        "configuration_sha256": hash_file(path), "runs_csv": str(source), "runs_csv_sha256": hash_file(source),
        "status": "running", "updated_utc": now(), "prepare_only": prepare_only, "jobs": {}}
    for row in rows:
        manifest["jobs"][row["run_id"]] = {"row": row, "state": "disabled" if row.get("enabled", "").lower() in ("false", "0") else "pending"}

    def save(event=None):
        manifest["updated_utc"] = now()
        write_json(out / "manifest.json", manifest)
        effective = ["effective_engine", "effective_model", "effective_zone_mode", "effective_vb_solar",
                     "effective_utilisation", "effective_shape", "workflow"]
        columns = list(rows[0]) + effective + ["state", "attempt", "fingerprint", "results", "diagnostic"]
        temp = out / "run_log.csv.tmp"
        with temp.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            for job in manifest["jobs"].values():
                values = {**job["row"], **{k: job.get(k, "") for k in columns if k not in job["row"]}}
                recipe = job.get("recipe", {})
                values.update({k: recipe.get("options", {}).get(k.removeprefix("effective_"), "")
                               for k in effective if k.startswith("effective_")})
                if recipe:
                    building = recipe["setup"].get("building")
                    if isinstance(building, dict):
                        shape = recipe["overrides"].get("shape", building.get("shape", "rectangle"))
                        values["effective_shape"] = shape.lower() if isinstance(shape, str) else str(shape)
                    else:
                        values["effective_shape"] = "source" if building is None else ""
                values["workflow"] = recipe.get("workflow", "")
                writer.writerow(values)
        temp.replace(out / "run_log.csv")
        if event:
            with (out / "events.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"time_utc": now(), **event}, allow_nan=False) + "\n")

    save()
    for run_id, job in manifest["jobs"].items():
        if job["state"] == "disabled":
            continue
        try:
            recipe, fingerprint = resolve_job(path, cfg, job["row"])
            job["fingerprint"] = fingerprint
            prior = previous.get(run_id, {})
            wanted = "prepared" if prepare_only else "complete"
            if (prior.get("state") == wanted and prior.get("fingerprint") == fingerprint
                    and prior.get("attempt") and prior.get("output_hashes")
                    and output_hashes(prior["attempt"]) == prior["output_hashes"]):
                job.update({k: v for k, v in prior.items() if k != "row"})
                save({"run_id": run_id, "event": "reused_verified_outputs"})
                continue
            folder = out / "jobs" / hashlib.sha256(run_id.encode()).hexdigest()[:12]
            folder.mkdir(parents=True, exist_ok=True)
            index = 1
            while (folder / f"a{index:03d}").exists():
                index += 1
            attempt = folder / f"a{index:03d}"
            attempt.mkdir()
            job.update(state="running", attempt=str(attempt), recipe=recipe)
            write_json(attempt / "recipe.json", recipe)
            save({"run_id": run_id, "event": "started", "attempt": str(attempt)})
            print(f"{run_id}: {recipe['options']['engine']} / {recipe['overrides'].get('geometry_format', recipe['setup'].get('geometry_format', 'source'))}", flush=True)
            with (attempt / "execution.log").open("w", encoding="utf-8") as log, redirect_stdout(log), redirect_stderr(log):
                state, results = execute_job(recipe, attempt, prepare_only)
            # Verify sources and calculation code remained stable during execution.
            if resolve_job(path, cfg, job["row"])[1] != fingerprint:
                raise ValueError("Source inputs or code changed during execution; rerun this job")
            job.update(state=state, results=results, output_hashes=output_hashes(attempt))
            save({"run_id": run_id, "event": state})
        except KeyboardInterrupt:
            job.update(state="interrupted", diagnostic="Interrupted by user")
            manifest["status"] = "interrupted"
            save({"run_id": run_id, "event": "interrupted"})
            raise
        except (Exception, SystemExit) as error:
            job.update(state="failed", diagnostic=f"{type(error).__name__}: {error}")
            save({"run_id": run_id, "event": "failed", "diagnostic": job["diagnostic"]})
            if cfg.get("stop_on_error", False):
                break
    collect_results(out, manifest["jobs"])
    checks = [] if prepare_only else compare_jobs(manifest["jobs"])
    write_json(out / "comparisons.json", {"checks": checks, "scope": "declared same-method input-route pairs", "atol": 1e-6, "rtol": 1e-9})
    accepted = {"disabled", "prepared" if prepare_only else "complete"}
    manifest["status"] = ("prepared" if prepare_only else "complete") if all(
        j["state"] in accepted for j in manifest["jobs"].values()) and all(c["status"] == "passed" for c in checks) else "failed"
    manifest["comparison_failures"] = sum(c["status"] != "passed" for c in checks)
    save({"event": "study_finished", "status": manifest["status"]})
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        out = run_study(args.config, args.output, resume=args.resume, prepare_only=args.prepare_only)
    except Exception as error:
        parser.exit(1, f"Study failed: {error}\n")
    status = load_json(out / "manifest.json")["status"]
    print(f"Study {status}: {out}")
    return 0 if status in ("complete", "prepared") else 1


if __name__ == "__main__":
    raise SystemExit(main())
