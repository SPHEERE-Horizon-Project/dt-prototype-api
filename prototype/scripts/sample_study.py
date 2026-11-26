"""Generate paired, seeded study rows; execute them with the existing study runner.

Sampling is outside the physical solvers. Marginals are independent; optional
inequalities condition the accepted joint distribution by rejection sampling.
No implicit correlations, clipping or probabilistic accuracy claims are made.
"""
import argparse
import csv
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dt_prototype.common.json_io import load_json
from dt_prototype.common.output_paths import validate_run_id
from dt_prototype.preparation import hash_file, strict_keys, write_json
from dt_prototype.study import HEADERS, NUMBERS, load_study

INTEGER_PARAMETERS = {"n_floors", "zone_count"}
RESERVED = {"run_id", "profile_id", "scenario_id", "sample_id", "seed", "enabled", "compare_to"}


def _positive_integer(value, label):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _finite(value):
    return type(value) in (int, float) and np.isfinite(value)


def sample_rows(settings):
    """Return accepted samples and paired scenarios in a deterministic order."""
    strict_keys(settings, {"schema_version", "description", "study_template", "sample_count", "seed",
                           "parameters", "scenarios", "constraints", "max_attempts"}, "sampling")
    if settings.get("schema_version") != "1.0":
        raise ValueError("sampling schema_version must be 1.0")
    count = _positive_integer(settings.get("sample_count"), "sample_count")
    seed = settings.get("seed")
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be an explicit nonnegative integer")
    budget = _positive_integer(settings.get("max_attempts", count * 100), "max_attempts")
    parameters = settings.get("parameters")
    if not isinstance(parameters, dict) or not parameters:
        raise ValueError("parameters must be a nonempty object")
    for field, spec in parameters.items():
        if field not in NUMBERS | INTEGER_PARAMETERS:
            raise ValueError(f"Unsupported sampled parameter: {field}")
        strict_keys(spec, {"distribution", "low", "high", "values"}, field)
        distribution = spec.get("distribution")
        if distribution == "choice":
            if set(spec) != {"distribution", "values"} or not isinstance(spec["values"], list) or not spec["values"]:
                raise ValueError(f"{field}: choice requires a nonempty values list")
            if any(not _finite(v) or (field in INTEGER_PARAMETERS and type(v) is not int) for v in spec["values"]):
                raise ValueError(f"{field}: invalid numeric choices")
            if len(set(spec["values"])) != len(spec["values"]):
                raise ValueError(f"{field}: duplicate choices would imply hidden weights")
        elif distribution in ("uniform", "integer"):
            if set(spec) != {"distribution", "low", "high"} or not all(_finite(spec[k]) for k in ("low", "high")):
                raise ValueError(f"{field}: finite low/high are required")
            if spec["low"] >= spec["high"]:
                raise ValueError(f"{field}: low must be less than high")
            if distribution == "integer" and any(type(spec[k]) is not int for k in ("low", "high")):
                raise ValueError(f"{field}: integer bounds required")
            if field in INTEGER_PARAMETERS and distribution != "integer":
                raise ValueError(f"{field}: integer distribution or integer choices required")
        else:
            raise ValueError(f"{field}: use uniform, integer or choice")
    constraints = settings.get("constraints", [])
    if not isinstance(constraints, list):
        raise ValueError("constraints must be a list")
    for constraint in constraints:
        strict_keys(constraint, {"left", "op", "right"}, "constraint")
        if (set(constraint) != {"left", "op", "right"} or constraint["left"] not in parameters
                or constraint["right"] not in parameters or constraint["op"] not in ("<", "<=")):
            raise ValueError("constraints compare sampled fields with < or <=")
    scenarios = settings.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("scenarios must be nonempty")
    identifiers = set()
    for scenario in scenarios:
        strict_keys(scenario, {"scenario_id", "profile_id", "overrides"}, "scenario")
        sid = scenario.get("scenario_id")
        validate_run_id(sid)
        if sid.casefold() in identifiers:
            raise ValueError("scenario IDs must be case-insensitively unique")
        identifiers.add(sid.casefold())
        if not isinstance(scenario.get("profile_id"), str) or not scenario["profile_id"].strip():
            raise ValueError("scenario profile_id is required")
        overrides = scenario.get("overrides", {})
        strict_keys(overrides, HEADERS - RESERVED - set(parameters), "scenario overrides")
        if any(type(v) not in (str, int, float, bool) or (type(v) in (int, float) and not np.isfinite(v)) for v in overrides.values()):
            raise ValueError("scenario overrides must be finite scalar CSV values")
    rng = np.random.default_rng(seed)
    samples, rows, attempts = [], [], 0
    while len(samples) < count and attempts < budget:
        attempts += 1
        values = {}
        for field, spec in sorted(parameters.items()):
            kind = spec["distribution"]
            if kind == "uniform":
                value = float(rng.uniform(spec["low"], spec["high"]))
            elif kind == "integer":
                value = int(rng.integers(spec["low"], spec["high"], endpoint=True))
            else:
                value = spec["values"][int(rng.integers(len(spec["values"])))]
            values[field] = value
        if any(not (values[c["left"]] < values[c["right"]] if c["op"] == "<" else
                    values[c["left"]] <= values[c["right"]]) for c in constraints):
            continue
        sample_id = f"s{len(samples) + 1:06d}"
        samples.append(dict(sample_id=sample_id, **values))
        for scenario in scenarios:
            run_id = f"{scenario['scenario_id']}__{sample_id}"
            validate_run_id(run_id)
            rows.append(dict(run_id=run_id, profile_id=scenario["profile_id"],
                             scenario_id=scenario["scenario_id"], sample_id=sample_id, seed=seed,
                             **values, **scenario.get("overrides", {})))
    if len(samples) != count:
        raise ValueError(f"Sampling budget exhausted: accepted {len(samples)} of {count} after {attempts} attempts")
    return samples, rows, dict(attempts=attempts, rejected=attempts - count,
                               bit_generator=type(rng.bit_generator).__name__, numpy=np.__version__)


def _write_rows(path, rows, first):
    fields = list(first) + sorted(set().union(*(set(row) for row in rows)) - set(first))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: str(v).lower() if type(v) is bool else v for k, v in row.items()})


def generate_study(configuration, output):
    source, out = Path(configuration).resolve(), Path(output).resolve()
    source_hash = hash_file(source)
    settings = load_json(source)
    samples, rows, audit = sample_rows(settings)
    if not isinstance(settings.get("study_template"), str) or not settings["study_template"].strip():
        raise ValueError("study_template must be a path")
    template = (source.parent / settings["study_template"]).resolve()
    template_hash = hash_file(template)
    _, study, _, _ = load_study(template)
    for row in rows:
        if row["profile_id"] not in study["profiles"]:
            raise ValueError(f"Unknown profile_id {row['profile_id']}")
    # Keep source-relative paths valid when the generated plan lives elsewhere.
    for profile in study["profiles"].values():
        profile["setup"] = str((template.parent / profile["setup"]).resolve())
    for key, path in study.get("weather", {}).items():
        study["weather"][key] = str((template.parent / path).resolve())
    for dataset in study.get("datasets", {}).values():
        dataset["geometry"] = str((template.parent / dataset["geometry"]).resolve())
    for profile in study.get("system_profiles", {}).values():
        profile["energy_config"] = str((template.parent / profile["energy_config"]).resolve())
    study["runs_csv"] = "runs.csv"
    source_hashes = {str(source): source_hash, str(template): template_hash}
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "study.json", study)
    write_json(out / "sampling.json", settings)
    _write_rows(out / "runs.csv", rows, ["run_id", "profile_id", "scenario_id", "sample_id", "seed"])
    _write_rows(out / "samples.csv", samples, ["sample_id"])
    load_study(out / "study.json")
    if any(hash_file(path) != expected for path, expected in source_hashes.items()):
        raise ValueError("Sampling inputs changed during generation")
    write_json(out / "sampling_manifest.json", dict(
        schema_version="1.0", status="complete", source_hashes=source_hashes,
        script_sha256=hash_file(__file__), seed=settings["seed"], samples=len(samples), runs=len(rows), **audit,
        interpretation="Independent marginals conditioned by declared inequalities; scenarios share accepted draws",
        validation="Study syntax checked; physical inputs require run_Study preflight",
        output_hashes={p.name: hash_file(p) for p in out.iterdir() if p.is_file()}))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    print(f"Prepared sampled study: {generate_study(args.config, args.output)}")


if __name__ == "__main__":
    main()
