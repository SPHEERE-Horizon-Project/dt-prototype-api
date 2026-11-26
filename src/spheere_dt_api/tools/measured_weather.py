"""Convert hourly station readings into an EPW: POST /weather/from-measured."""

from __future__ import annotations

from dt_prototype.common.preprocessing.measured_weather import load_config
from fastapi import FastAPI

from ..core import (
    Context,
    EmptyMetadata,
    Job,
    Part,
    ReadResult,
    RequestValues,
    Run,
    Tool,
    json_object,
    python,
    read_json,
    read_manifest,
    route,
    write_json,
)

TOOL = Tool("measured_weather")
PARTS = {
    "run_id": Part("text", required=False),
    "config": Part("json"),
    "measured_csv": Part("file"),
    "base_epw": Part("file"),
}


def stager(run: Run, values: RequestValues) -> Job[EmptyMetadata]:
    config = json_object(values["config"], "config")
    for field, name in {"measured_csv": "measured.csv", "base_epw": "base.epw"}.items():
        (run.inputs / name).write_bytes(values[field])
        config[field] = name
    path = run.inputs / "config.json"
    write_json(path, config)
    load_config(path)
    command = python(
        "-m",
        "dt_prototype.common.preprocessing.measured_weather",
        "--config",
        str(path),
        "--output",
        str(run.results),
    )
    return Job(command, {})


def reader(run: Run, meta: EmptyMetadata) -> ReadResult:
    manifest = read_manifest(run.results / "manifest.json", root=run.root, path_keys=True)
    report = read_json(run.results / "weather_report.json", run.root, path_keys=True)
    return ReadResult.reported(
        {"manifest": manifest, "report": report}, manifest.get("status"), {"complete": 0}
    )


def register(app: FastAPI, context: Context) -> None:
    route(
        app,
        context,
        TOOL,
        "/weather/from-measured",
        "convertMeasuredWeather",
        PARTS,
        stager,
        reader,
    )
