"""Calculate KPIs from completed runs and uploaded data: POST /kpi."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from dt_prototype.postprocessing.settings import load_settings
from fastapi import FastAPI

from ..core import (
    PROTOTYPE,
    Context,
    EmptyMetadata,
    InputError,
    Job,
    Part,
    ReadResult,
    RequestValues,
    Run,
    Tool,
    json_object,
    python,
    read_manifest,
    read_table,
    route,
    write_json,
)
from ..project import WEATHER_PARTS, resolve_weather

TOOL = Tool("kpi")
SOURCE_TABLES = ("reference_areas", "recorded", "sensors")
RUN_LISTS = {"energy_runs": "energy", "inverse_runs": "inverse", "alignments": "align"}
PARTS = {
    "run_id": Part("text", required=False),
    "settings": Part("json"),
    **{name: Part("file", required=False) for name in (*SOURCE_TABLES, "targets")},
    "sensor_files": Part("files", required=False),
    **WEATHER_PARTS,
}


def stage_sensors(path: Path, registry: bytes, uploads: dict[str, bytes]) -> None:
    """Point the sensor registry at the corresponding staged uploads."""
    rows = csv.DictReader(io.StringIO(registry.decode("utf-8-sig"), newline=""))
    fields = rows.fieldnames or []
    if "file" not in fields:
        raise InputError("The sensor registry needs a file column", "sensors")
    names = {}
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            if None in row:
                raise InputError("A sensor registry row has more values than the header", "sensors")
            name = (row["file"] or "").strip()
            if name not in uploads:
                raise InputError(f"Upload the sensor file {name!r} in sensor_files", "sensor_files")
            if name not in names:
                names[name] = f"sensor_{len(names)}.csv"
                (path.parent / names[name]).write_bytes(uploads[name])
            writer.writerow({**row, "file": names[name]})


def bind_run(context: Context, value: object, tool: str, field: str) -> tuple[dict, Run]:
    selection = json_object(value, field)
    if "results" in selection:
        raise InputError("Use result_run_id for saved results", field)
    earlier = context.completed(selection.pop("result_run_id", None), {tool}, field)
    selection["results"] = str(earlier.results)
    return selection, earlier


def bind_sources(context: Context, run: Run, values: RequestValues, sources: dict) -> None:
    if "facts" in sources or any(name in sources for name in SOURCE_TABLES):
        raise InputError(
            "Use facts_run_id or the multipart CSV fields for source files", "settings.sources"
        )
    if "facts_run_id" in sources:
        field = "settings.sources.facts_run_id"
        earlier = context.completed(sources.pop("facts_run_id"), {"building_facts"}, field)
        sources["facts"] = str(earlier.results / "building_facts.csv")
    for name, tool in RUN_LISTS.items():
        if name not in sources:
            continue
        field = f"settings.sources.{name}"
        if not isinstance(sources[name], list):
            raise InputError(f"{field} must be an array", field)
        selections = []
        for index, value in enumerate(sources[name]):
            selection, earlier = bind_run(context, value, tool, f"{field}[{index}]")
            selection.setdefault("run_id", earlier.run_id)
            selections.append(selection)
        sources[name] = selections
    if sources.get("assessment") is not None:
        sources["assessment"], _ = bind_run(
            context, sources["assessment"], "assessment", "settings.sources.assessment"
        )
    if "sensor_files" in values and "sensors" not in values:
        raise InputError("Send a sensors registry with sensor_files", "sensors")
    for name in SOURCE_TABLES:
        if name not in values:
            continue
        path = run.inputs / f"{name}.csv"
        if name == "sensors":
            stage_sensors(path, values[name], values.get("sensor_files", {}))
        else:
            path.write_bytes(values[name])
        sources[name] = path.name


def stage_settings(context: Context, run: Run, values: RequestValues) -> Path:
    settings = json_object(values["settings"], "settings")
    if "catalogue" in settings or "targets" in settings:
        raise InputError("The catalogue is bundled. Upload targets in the targets part", "settings")
    settings.setdefault("settings_id", run.run_id)
    settings.setdefault("area_basis", "net_conditioned_area_m2")
    catalogue = run.inputs / "kpi_catalogue.csv"
    catalogue.write_bytes((PROTOTYPE / "configs" / catalogue.name).read_bytes())
    settings["catalogue"] = catalogue.name
    sources = json_object(settings.get("sources", {}), "settings.sources")
    bind_sources(context, run, values, sources)
    settings["sources"] = sources
    if "targets" in values:
        path = run.inputs / "targets.csv"
        path.write_bytes(values["targets"])
        settings["targets"] = path.name
    comfort = settings.get("comfort")
    if isinstance(comfort, dict) and comfort.get("weather_epw") is not None:
        raise InputError("Send comfort weather as a multipart weather source", "settings.comfort")
    if "weather_epw" in values or "weather_run_id" in values:
        comfort = json_object(comfort, "settings.comfort")
        path = run.inputs / "weather.epw"
        path.write_bytes(resolve_weather(context, values))
        settings["comfort"] = {**comfort, "weather_epw": path.name}
    path = run.inputs / "settings.json"
    write_json(path, settings)
    load_settings(path)
    return path


def reader(run: Run, meta: EmptyMetadata) -> ReadResult:
    report = read_manifest(run.results / "postprocessing.json", root=run.root, path_keys=True)
    return ReadResult.reported(
        {
            "report": report,
            "kpis": read_table(run.results / "kpis.csv"),
            "coverage": read_table(run.results / "coverage.csv"),
        },
        report.get("status"),
        {"complete": 0},
    )


def register(app: FastAPI, context: Context) -> None:
    def stager(run: Run, values: RequestValues) -> Job[EmptyMetadata]:
        settings = stage_settings(context, run, values)
        command = python(
            "-m",
            "dt_prototype.postprocessing.cli",
            "--settings",
            str(settings),
            "--output",
            str(run.results),
        )
        return Job(command, {})

    route(
        app,
        context,
        TOOL,
        "/kpi",
        "runKpis",
        PARTS,
        stager,
        reader,
        invalid_code={"weather_epw": "invalid_weather"},
    )
