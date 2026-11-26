"""Align an energy run with meter readings by month: POST /align."""

from __future__ import annotations

from dt_prototype.postprocessing.alignment import load_config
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
    read_manifest,
    read_table,
    route,
    write_json,
)

TOOL = Tool("align")
PARTS = {
    "run_id": Part("text", required=False),
    "config": Part("json"),
    "energy_run_id": Part("text"),
    "observations": Part("file"),
}


def reader(run: Run, meta: EmptyMetadata) -> ReadResult:
    manifest = read_manifest(run.results / "manifest.json", root=run.root, path_keys=True)
    return ReadResult.reported(
        {
            "manifest": manifest,
            "aligned_monthly": read_table(run.results / "aligned_monthly.csv"),
        },
        manifest.get("status"),
        {"complete": 0},
    )


def register(app: FastAPI, context: Context) -> None:
    def stager(run: Run, values: RequestValues) -> Job[EmptyMetadata]:
        energy = context.completed(values["energy_run_id"], {"energy"}, "energy_run_id")
        config = json_object(values["config"], "config")
        config.setdefault("alignment_id", run.run_id)
        selection = json_object(config.get("energy_run"), "config.energy_run")
        measured = json_object(config.get("measured"), "config.measured")
        observations = run.inputs / "observations.csv"
        observations.write_bytes(values["observations"])
        config["energy_run"] = {**selection, "results": str(energy.results)}
        config["measured"] = {**measured, "observations": observations.name}
        path = run.inputs / "config.json"
        write_json(path, config)
        load_config(path)
        command = python(
            "-m",
            "dt_prototype.postprocessing.alignment",
            "--config",
            str(path),
            "--output",
            str(run.results),
        )
        return Job(command, {})

    route(app, context, TOOL, "/align", "alignEnergyWithMeters", PARTS, stager, reader)
