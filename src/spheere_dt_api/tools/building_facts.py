"""Project floor areas and thermal envelope properties: POST /building-facts."""

from __future__ import annotations

from fastapi import FastAPI

from ..core import (
    PROTOTYPE,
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
    read_manifest,
    read_table,
    route,
)
from ..project import WEATHER_PARTS, resolve_weather, validated_project, write_project

TOOL = Tool("building_facts")
PARTS = {"run_id": Part("text", required=False), "project": Part("json"), **WEATHER_PARTS}


def reader(run: Run, meta: EmptyMetadata) -> ReadResult:
    manifest = read_manifest(run.results / "manifest.json", root=run.root)
    return ReadResult.reported(
        {
            "manifest": manifest,
            "building_facts": read_table(run.results / "building_facts.csv"),
        },
        manifest.get("status"),
        {"complete": 0},
    )


def register(app: FastAPI, context: Context) -> None:
    def stager(run: Run, values: RequestValues) -> Job[EmptyMetadata]:
        project = json_object(values["project"], "project")
        project.setdefault("run_id", run.run_id)
        validated_project("monthly", project)
        config = write_project(run.inputs, project, resolve_weather(context, values))
        command = python(
            str(PROTOTYPE / "runners" / "run_Building_facts.py"),
            "--config",
            str(config),
            "--output",
            str(run.results),
        )
        return Job(command, {})

    route(
        app,
        context,
        TOOL,
        "/building-facts",
        "runBuildingFacts",
        PARTS,
        stager,
        reader,
        invalid_code={"weather_epw": "invalid_weather"},
    )
