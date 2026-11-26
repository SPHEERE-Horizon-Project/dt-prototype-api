"""Recipes: forward, inverse and KPI steps run in order from one configuration file.

A recipe (schema 1.0) is ``{"schema_version", "recipe_id", "description",
"stages": [...]}``. Each stage has an ``id`` (a run identifier), a ``type`` and
the fields of that type; ``enabled: false`` skips it. Paths are relative to the
recipe file. Stage types:

=========  ==========================================  ============================
type       fields                                       runs
=========  ==========================================  ============================
facts      config                                       dt-building-facts
weather    config                                       dt-weather-from-measured
energy     config, energy_config, [engine, model,       dt-energy-carriers
           diagnostics, bind]
pipeline   config                                       dt-pipeline (JSON unchanged)
inverse    config, [bind]                               dt-inverse-models
calibrate  config, [bind]                               dt-calibrate
align      config, [bind]                               dt-align
kpi        settings, [bind]                             dt-kpi
=========  ==========================================  ============================

``bind`` maps a dotted field of the stage's configuration (list items by
index, e.g. ``sources.energy_runs.0.results``) to a value. A value
``"@<stage>"`` is the output folder of an earlier stage, ``"@<stage>/<path>"``
a file inside it; only earlier, enabled stages can be named. The stage's
configuration is copied with its relative paths made absolute and the
bindings applied, and that copy is what the tool runs on; the original files
are never changed. Inverse, align and KPI stages always run on such a copy; an
energy stage only when it has ``bind`` (its project configuration is copied,
for example to use the EPW of a weather stage), otherwise on the file itself.

Every stage writes into ``<output>/<id>/`` through the same command a person
would run. The recipe manifest records each stage's status (``complete``,
``failed``, ``skipped``, ``not_run``), its resolved configuration and hashes.
After a failure the later stages do not run and completed stages are kept.
Loops, parallel stages and resume are not part of this version.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import copy
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sys

from dt_prototype import __version__
from dt_prototype.common.json_io import load_json
from dt_prototype.common.output_paths import validate_run_id
from dt_prototype.common.solvers import DIAGNOSTICS, ENGINE_CHOICES, RC_MODELS

SCHEMA_VERSION = "1.0"
RECIPE_KEYS = {"schema_version", "recipe_id", "description", "stages"}
COMMON_KEYS = {"id", "type", "enabled", "description"}
STAGE_TYPES = {
    "facts": ({"config"}, set()),
    "weather": ({"config"}, set()),
    "energy": ({"config", "energy_config"}, {"engine", "model", "diagnostics", "bind"}),
    "pipeline": ({"config"}, set()),
    "inverse": ({"config"}, {"bind"}),
    "calibrate": ({"config"}, {"bind"}),
    "align": ({"config"}, {"bind"}),
    "kpi": ({"settings"}, {"bind"}),
}
# Path fields of the configurations a stage copies, made absolute in the copy.
PATH_FIELDS = {
    "kpi": ("catalogue", "targets", "sources.facts", "sources.reference_areas", "sources.recorded", "sources.sensors",
            "sources.energy_runs.*.results", "sources.inverse_runs.*.results", "sources.assessment.results",
            "sources.alignments.*.results", "comfort.weather_epw"),
    "inverse": ("source.observations", "source.weather", "source.results", "source.project_config", "model_dir",
                "opendsm_python"),
    "align": ("energy_run.results", "measured.observations"),
    "calibrate": ("setup", "measured.observations", "periods.*.weather.epw", "periods.*.weather.monthly_mean_csv",
                  "bridge.inverse_artifact", "bridge.reference_check", "bridge.reference_check.predictions",
                  "bridge.submeters.observations"),
    # project configuration of an energy stage with bind
    "energy": ("inputs.geometry", "inputs.weather_epw", "inputs.envelopes", "inputs.schedules", "inputs.systems",
               "shading.factors_file"),
}
ALWAYS_RESOLVED = ("inverse", "calibrate", "align", "kpi")
OPTION_CHOICES = {"engine": ENGINE_CHOICES, "model": RC_MODELS, "diagnostics": DIAGNOSTICS}
STATUSES = ("complete", "failed", "skipped", "not_run")
# Each tool's own record of the run; the stage is complete only when it says so.
MANIFESTS = {"kpi": "postprocessing.json"}
_REFERENCE = re.compile(r"^@(?P<stage>[A-Za-z0-9][A-Za-z0-9_-]{0,63})(?:/(?P<path>.+))?$")
_FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.([A-Za-z_][A-Za-z0-9_]*|[0-9]+))*$")


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_recipe(path: str | Path) -> dict:
    """Read and validate a recipe; references must name earlier, enabled stages."""
    path = Path(path).resolve()
    recipe = load_json(path)
    if not isinstance(recipe, dict) or set(recipe) - RECIPE_KEYS:
        raise ValueError(f"recipe: unknown fields {sorted(set(recipe or {}) - RECIPE_KEYS)}")
    if recipe.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"recipe: schema_version must be {SCHEMA_VERSION!r}")
    validate_run_id(recipe.get("recipe_id"))
    stages = recipe.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ValueError("recipe: stages must be a non-empty list")
    base, seen, enabled = path.parent, set(), set()
    for index, stage in enumerate(stages):
        label = f"stage {index}"
        if not isinstance(stage, dict) or stage.get("type") not in STAGE_TYPES:
            raise ValueError(f"{label}: type must be one of {sorted(STAGE_TYPES)}")
        required, optional = STAGE_TYPES[stage["type"]]
        unknown = set(stage) - COMMON_KEYS - required - optional
        missing = ({"id"} | required) - set(stage)
        if unknown or missing:
            raise ValueError(f"{label} ({stage['type']}): unknown fields {sorted(unknown)}, missing {sorted(missing)}")
        validate_run_id(stage["id"])
        label = f"stage {stage['id']}"
        if stage["id"] in seen:
            raise ValueError(f"{label}: duplicate stage id")
        if type(stage.get("enabled", True)) is not bool:
            raise ValueError(f"{label}: enabled must be true or false")
        if not isinstance(stage.get("description", ""), str):
            raise ValueError(f"{label}: description must be text")
        for key, choices in OPTION_CHOICES.items():
            if key in stage and stage[key] not in choices:
                raise ValueError(f"{label}: {key} must be one of {list(choices)}")
        if "model" in stage and stage.get("engine") != "Dynamic_RC":
            raise ValueError(f"{label}: model applies only to engine Dynamic_RC")
        for field in required:
            value = stage[field]
            if not isinstance(value, str) or value.startswith("@") or not (base / value).is_file():
                raise ValueError(f"{label}: {field} must be an existing file path")
        bind = stage.get("bind", {})
        if not isinstance(bind, dict):
            raise ValueError(f"{label}: bind must be an object")
        for key, value in bind.items():
            if not _FIELD.match(key):
                raise ValueError(f"{label}: bind key {key!r} must be a dotted field name")
            match = _REFERENCE.match(value) if isinstance(value, str) else None
            if isinstance(value, str) and value.startswith("@"):
                if match is None:
                    raise ValueError(f"{label}: malformed reference {value!r}")
                if match["stage"] not in seen:
                    raise ValueError(f"{label}: {value!r} names a stage that does not come earlier")
                if match["stage"] not in enabled:
                    raise ValueError(f"{label}: {value!r} names a disabled stage")
                if match["path"] and (".." in Path(match["path"]).parts or Path(match["path"]).is_absolute()):
                    raise ValueError(f"{label}: {value!r} must stay inside the stage folder")
        if bind:
            config = load_json(base / stage["settings" if stage["type"] == "kpi" else "config"])
            for key in bind:
                try:
                    _set(copy.deepcopy(config), key, None)
                except ValueError as error:
                    raise ValueError(f"{label}: {error}") from None
        seen.add(stage["id"])
        if stage.get("enabled", True):
            enabled.add(stage["id"])
    return recipe


def _parts(key: str):
    return [int(part) if part.isdigit() else part for part in key.split(".")]


def _get_paths(data, pattern: str):
    """(container, key) pairs of a dotted pattern; ``*`` walks a list."""
    targets = [(None, None, data)]
    for part in pattern.split("."):
        nxt = []
        for _, _, value in targets:
            if part == "*" and isinstance(value, list):
                nxt += [(value, i, item) for i, item in enumerate(value)]
            elif isinstance(value, dict) and part in value:
                nxt.append((value, part, value[part]))
        targets = nxt
    return [(container, key) for container, key, _ in targets if container is not None]


def _set(data, key: str, value) -> None:
    parts, target = _parts(key), data
    for part in parts[:-1]:
        try:
            target = target[part]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError(f"bind: field {key!r} does not exist in the configuration") from error
    last = parts[-1]
    if isinstance(target, list) and isinstance(last, int) and last < len(target):
        target[last] = value
    elif isinstance(target, dict):
        target[last] = value
    else:
        raise ValueError(f"bind: field {key!r} does not exist in the configuration")


def resolve_config(stage: dict, base: Path, folders: dict) -> dict:
    """The stage's configuration with absolute paths and bindings applied (pure, no file writes)."""
    field = "settings" if stage["type"] == "kpi" else "config"
    source = (base / stage[field]).resolve()
    data = copy.deepcopy(load_json(source))
    for pattern in PATH_FIELDS.get(stage["type"], ()):
        for container, key in _get_paths(data, pattern):
            value = container[key]
            if isinstance(value, str) and value.strip():
                container[key] = str((source.parent / value).resolve())
    for key, value in stage.get("bind", {}).items():
        if isinstance(value, str) and value.startswith("@"):
            match = _REFERENCE.match(value)
            folder = folders[match["stage"]]
            value = str(folder / match["path"]) if match["path"] else str(folder)
        _set(data, key, value)
    return data


def _run_tool(stage: dict, base: Path, target: Path, resolved: Path | None) -> int:
    """Run the stage through its command-line entry point; return the exit code."""
    kind = stage["type"]
    path = lambda key: str((base / stage[key]).resolve())  # noqa: E731
    if kind == "facts":
        from dt_prototype.common.building_facts import main
        main(["--config", path("config"), "--output", str(target)])
        return 0
    if kind == "weather":
        from dt_prototype.common.preprocessing.measured_weather import main
        return int(main(["--config", path("config"), "--output", str(target)]) or 0)
    if kind == "energy":
        from dt_prototype.Energy_carriers.cli import main
        config = str(resolved) if resolved is not None else path("config")
        args = ["--config", config, "--energy-config", path("energy_config"), "--output", str(target)]
        for key in ("engine", "model", "diagnostics"):
            if key in stage:
                args += [f"--{key}", str(stage[key])]
        main(args)
        return 0
    if kind == "pipeline":
        from dt_prototype.pipeline import main
        return int(main(["--config", path("config"), "--output", str(target)]) or 0)
    if kind == "inverse":
        from dt_prototype.Inverse_models.cli import main
        return int(main(["--config", str(resolved), "--output", str(target)]) or 0)
    if kind == "calibrate":
        from dt_prototype.calibration import main
        return int(main(["--config", str(resolved), "--output", str(target)]) or 0)
    if kind == "align":
        from dt_prototype.postprocessing.alignment import main
        return int(main(["--config", str(resolved), "--output", str(target)]) or 0)
    from dt_prototype.postprocessing.cli import main
    main(["--settings", str(resolved), "--output", str(target)])
    return 0


def run_recipe(path: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    path, output = Path(path).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    recipe = load_recipe(path)
    output.mkdir(parents=True)
    (output / "_recipe").mkdir()
    manifest = dict(schema_version=SCHEMA_VERSION, tool="dt-recipe", version=__version__, status="running",
                    recipe_id=recipe["recipe_id"], recipe=str(path), recipe_sha256=_sha256(path), command=command,
                    started_utc=datetime.now(timezone.utc).isoformat(),
                    stages=[dict(id=s["id"], type=s["type"], status="not_run") for s in recipe["stages"]])
    write = lambda: (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")  # noqa: E731
    write()
    folders, failed = {}, False
    for stage, entry in zip(recipe["stages"], manifest["stages"]):
        if failed:
            continue
        if not stage.get("enabled", True):
            entry["status"] = "skipped"
            write()
            continue
        target = output / stage["id"]
        entry.update(directory=str(target), started_utc=datetime.now(timezone.utc).isoformat())
        log = io.StringIO()
        try:
            resolved = None
            if stage["type"] in ALWAYS_RESOLVED or (stage["type"] == "energy" and "bind" in stage):
                resolved = output / "_recipe" / f"{stage['id']}.json"
                resolved.write_text(json.dumps(resolve_config(stage, path.parent, folders), indent=2) + "\n",
                                    encoding="utf-8")
                entry["resolved_config"] = str(resolved)
                entry["resolved_config_sha256"] = _sha256(resolved)
            with redirect_stdout(log), redirect_stderr(log):
                code = _run_tool(stage, path.parent, target, resolved)
            tool = target / MANIFESTS.get(stage["type"], "manifest.json")
            status = load_json(tool).get("status") if tool.is_file() else None
            entry["output_manifest_sha256"] = _sha256(tool) if tool.is_file() else None
            entry["tool_status"] = status
            if code != 0 or status != "complete":
                raise RuntimeError(f"stage {stage['id']} ended with exit code {code} and status {status!r}")
            entry["status"] = "complete"
            folders[stage["id"]] = target
        except (Exception, SystemExit) as error:
            entry.update(status="failed", error=f"{type(error).__name__}: {error}")
            failed = True
        entry["log"] = log.getvalue()[-4000:]
        entry["completed_utc"] = datetime.now(timezone.utc).isoformat()
        write()
    manifest.update(status="failed" if failed else "complete", completed_utc=datetime.now(timezone.utc).isoformat())
    write()
    return output


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Run forward, inverse and KPI stages from one recipe")
    parser.add_argument("--config", type=Path, required=True, help="Recipe JSON (schema 1.0)")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-recipe", *argv]
    out = run_recipe(args.config, args.output, command)
    status = load_json(out / "manifest.json")["status"]
    print(f"Recipe {status}: {out}")
    return 0 if status == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
