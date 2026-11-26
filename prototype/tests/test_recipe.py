"""WP9: recipes run forward, inverse and KPI stages through the existing commands."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from dt_prototype.common.building_facts import main as facts_main
from dt_prototype.Energy_carriers.cli import main as energy_main
from dt_prototype.Inverse_models.cli import main as inverse_main
from dt_prototype.pipeline import main as pipeline_main
from dt_prototype.postprocessing.cli import main as kpi_main
from dt_prototype.recipe import STAGE_TYPES, STATUSES, load_recipe, main, resolve_config, run_recipe
from scripts.compare_runs import compare_runs

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "configs" / "example.json"
ENERGY = ROOT / "configs" / "energy_example.json"
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
PIPELINE = ROOT / "configs" / "pipeline_inverse_example.json"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path: Path, data) -> Path:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def kpi_settings(folder: Path, facts="placeholder", results="placeholder") -> Path:
    """Settings with relative paths, as a person would write them next to the recipe."""
    return write(folder / "kpi_settings.json", dict(
        schema_version="1.0", settings_id="recipe_test", catalogue=os.path.relpath(CATALOGUE, folder), select="all",
        area_basis="net_conditioned_area_m2", comfort={"enabled": False}, carbon_price_per_kgCO2e=0.08,
        sources=dict(facts=facts, energy_runs=[dict(run_id="mss", scenario_id="baseline", results=results,
                                                    model="Monthly_SS",
                                                    representations=["native_single_zone",
                                                                     "sum_of_independent_zones"])])))


def facts_stage(**extra):
    return dict(id="facts", type="facts", config=str(PROJECT), **extra)


def forward_stage(energy=ENERGY, **extra):
    return dict(id="forward", type="energy", config=str(PROJECT), energy_config=str(energy), engine="Monthly_SS",
                diagnostics="core", **extra)


def kpi_stage(**extra):
    bind = {"sources.facts": "@facts/building_facts.csv", "sources.energy_runs.0.results": "@forward"}
    return dict(id="kpi", type="kpi", settings="kpi_settings.json", bind=extra.pop("bind", bind), **extra)


def recipe(folder: Path, stages, name="recipe.json", **extra) -> Path:
    return write(folder / name, dict(schema_version="1.0", recipe_id="test", stages=stages, **extra))


@pytest.fixture(scope="module")
def forward_kpi(tmp_path_factory):
    """The same forward -> KPI chain as one recipe and as three commands run by hand."""
    folder = tmp_path_factory.mktemp("forward_kpi")
    settings = kpi_settings(folder)
    original = sha(settings)
    path = recipe(folder, [facts_stage(), forward_stage(), kpi_stage()])
    code = main(["--config", str(path), "--output", str(folder / "recipe_run")])
    hand = folder / "by_hand"
    facts_main(["--config", str(PROJECT), "--output", str(hand / "facts")])
    energy_main(["--config", str(PROJECT), "--energy-config", str(ENERGY), "--engine", "Monthly_SS",
                 "--diagnostics", "core", "--output", str(hand / "forward")])
    hand_settings = kpi_settings(hand, facts="facts/building_facts.csv", results="forward")
    kpi_main(["--settings", str(hand_settings), "--output", str(hand / "kpi")])
    return dict(folder=folder, run=folder / "recipe_run", hand=hand, code=code, recipe=path, settings=settings,
                original_settings_sha256=original)


def test_forward_kpi_recipe_equals_the_commands_run_by_hand(forward_kpi):
    run, hand = forward_kpi["run"], forward_kpi["hand"]
    assert forward_kpi["code"] == 0
    for stage in ("facts", "forward", "kpi"):
        report = compare_runs(hand / stage, run / stage)
        assert report["status"] == "identical", (stage, report["differing_tables"], report["only_in_reference"],
                                                 report["only_in_candidate"])
        assert report["tables_compared"] > 0
    for table in ("kpis.csv", "coverage.csv"):
        assert (run / "kpi" / table).read_bytes() == (hand / "kpi" / table).read_bytes()


def test_recipe_manifest_records_statuses_hashes_and_resolved_configuration(forward_kpi):
    run = forward_kpi["run"]
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete" and manifest["tool"] == "dt-recipe"
    assert manifest["recipe_sha256"] == sha(forward_kpi["recipe"])
    assert [(s["id"], s["status"]) for s in manifest["stages"]] == [
        ("facts", "complete"), ("forward", "complete"), ("kpi", "complete")]
    tool_manifests = {"facts": "manifest.json", "forward": "manifest.json", "kpi": "postprocessing.json"}
    for entry in manifest["stages"]:
        assert Path(entry["directory"]) == run / entry["id"]
        assert entry["output_manifest_sha256"] == sha(run / entry["id"] / tool_manifests[entry["id"]])
        assert entry["tool_status"] == "complete"
    kpi = manifest["stages"][2]
    resolved = Path(kpi["resolved_config"])
    assert resolved == run / "_recipe" / "kpi.json" and kpi["resolved_config_sha256"] == sha(resolved)
    data = json.loads(resolved.read_text(encoding="utf-8"))
    assert data["sources"]["facts"] == str(run / "facts" / "building_facts.csv")
    assert data["sources"]["energy_runs"][0]["results"] == str(run / "forward")
    assert Path(data["catalogue"]) == CATALOGUE  # relative path made absolute against the settings file
    # The KPI tool ran on the resolved copy; the person's settings file is unchanged.
    assert sha(forward_kpi["settings"]) == forward_kpi["original_settings_sha256"]
    assert "placeholder" in forward_kpi["settings"].read_text(encoding="utf-8")


def test_failure_in_stage_two_keeps_stage_one_and_does_not_run_later_stages(tmp_path):
    kpi_settings(tmp_path)
    broken = write(tmp_path / "energy_broken.json", {})
    path = recipe(tmp_path, [facts_stage(), forward_stage(energy=broken), kpi_stage()])
    out = tmp_path / "run"
    assert main(["--config", str(path), "--output", str(out)]) == 1
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    facts, forward, kpi = manifest["stages"]
    assert facts["status"] == "complete" and forward["status"] == "failed" and kpi["status"] == "not_run"
    assert forward["error"]
    assert facts["output_manifest_sha256"] == sha(out / "facts" / "manifest.json")
    assert (out / "facts" / "building_facts.csv").is_file()
    assert not (out / "kpi").exists() and not (out / "_recipe" / "kpi.json").exists()
    assert set(manifest) >= {"started_utc", "completed_utc", "recipe_sha256", "version"}


def test_disabled_stage_is_skipped_and_the_rest_runs(tmp_path):
    path = recipe(tmp_path, [facts_stage(), forward_stage(enabled=False)])
    out = run_recipe(path, tmp_path / "run")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete"
    assert [s["status"] for s in manifest["stages"]] == ["complete", "skipped"]
    assert not (out / "forward").exists()


def test_forward_inverse_kpi_chain_binds_folders_and_absolutises_relative_paths(tmp_path):
    inverse = write(tmp_path / "inverse.json", dict(
        schema_version="1.0", operation="fit", models=["5p_monthly"],
        source=dict(type="energy_run", results="placeholder", project_config=os.path.relpath(PROJECT, tmp_path),
                    resolution="monthly", target="grid_import_kWh", models=["Monthly_SS"])))
    write(tmp_path / "kpi_inverse.json", dict(
        schema_version="1.0", settings_id="recipe_inverse", catalogue=str(CATALOGUE), select=["E4", "E5", "E6"],
        area_basis="net_conditioned_area_m2",
        sources=dict(inverse_runs=[dict(run_id="fit", results="placeholder", role="fit")])))
    path = recipe(tmp_path, [
        forward_stage(),
        dict(id="fit", type="inverse", config=inverse.name, bind={"source.results": "@forward"}),
        dict(id="kpi", type="kpi", settings="kpi_inverse.json", bind={"sources.inverse_runs.0.results": "@fit"})])
    out = run_recipe(path, tmp_path / "run")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete", [s.get("error") for s in manifest["stages"]]
    resolved = json.loads((out / "_recipe" / "fit.json").read_text(encoding="utf-8"))
    assert resolved["source"]["results"] == str(out / "forward")
    assert Path(resolved["source"]["project_config"]) == PROJECT
    # The inverse stage equals the inverse command run on the resolved copy.
    assert inverse_main(["--config", str(out / "_recipe" / "fit.json"), "--output", str(tmp_path / "hand_fit")]) == 0
    assert compare_runs(tmp_path / "hand_fit", out / "fit")["status"] == "identical"
    kpis = (out / "kpi" / "kpis.csv").read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("E4,inverse_fit,") and ",complete," in line for line in kpis)


def test_pipeline_stage_runs_the_existing_pipeline_file_unchanged(tmp_path):
    before = sha(PIPELINE)
    path = recipe(tmp_path, [dict(id="pipeline", type="pipeline", config=str(PIPELINE))])
    out = run_recipe(path, tmp_path / "run")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete", manifest["stages"][0].get("error")
    assert "resolved_config" not in manifest["stages"][0]
    assert pipeline_main(["--config", str(PIPELINE), "--output", str(tmp_path / "hand")]) == 0
    report = compare_runs(tmp_path / "hand", out / "pipeline")
    assert report["status"] == "identical" and report["tables_compared"] > 0
    assert sha(PIPELINE) == before


def test_resolve_config_is_pure(tmp_path):
    settings = kpi_settings(tmp_path)
    before = sha(settings)
    stage = kpi_stage()
    data = resolve_config(stage, tmp_path, {"facts": tmp_path / "f", "forward": tmp_path / "g"})
    assert data["sources"]["facts"] == str(tmp_path / "f" / "building_facts.csv")
    assert data["sources"]["energy_runs"][0]["results"] == str(tmp_path / "g")
    assert sha(settings) == before


BAD = {
    "unknown stage type": ([dict(id="x", type="calibration", config=str(PROJECT))], "type must be one of"),
    "forward reference": ([facts_stage(), kpi_stage(), forward_stage()], "does not come earlier"),
    "reference to itself": ([facts_stage(), forward_stage(),
                             kpi_stage(bind={"sources.energy_runs.0.results": "@kpi"})], "does not come earlier"),
    "reference to a disabled stage": ([facts_stage(), forward_stage(enabled=False), kpi_stage()], "disabled stage"),
    "unknown field": ([facts_stage(output="x")], "unknown fields ['output']"),
    "missing field": ([dict(id="forward", type="energy", config=str(PROJECT))], "missing ['energy_config']"),
    "duplicate id": ([facts_stage(), facts_stage()], "duplicate stage id"),
    "invalid id": ([dict(id="../x", type="facts", config=str(PROJECT))], "run_id must be"),
    "missing file": ([dict(id="facts", type="facts", config="nowhere.json")], "must be an existing file path"),
    "reference as a file field": ([facts_stage(), dict(id="f2", type="facts", config="@facts")],
                                  "must be an existing file path"),
    "malformed reference": ([facts_stage(), forward_stage(), kpi_stage(bind={"sources.facts": "@"})],
                            "malformed reference"),
    "reference leaving the stage folder": ([facts_stage(), forward_stage(),
                                            kpi_stage(bind={"sources.facts": "@facts/../x.csv"})],
                                           "must stay inside the stage folder"),
    "bind field absent from the configuration": ([facts_stage(), forward_stage(),
                                                  kpi_stage(bind={"sources.energy_runs.3.results": "@forward"})],
                                                 "does not exist in the configuration"),
    "bind key not a dotted name": ([facts_stage(), forward_stage(), kpi_stage(bind={"sources..facts": "x"})],
                                   "dotted field name"),
    "model without Dynamic_RC": ([forward_stage(model="5R1C")], "model applies only to engine Dynamic_RC"),
    "engine not offered": ([dict(forward_stage(), engine="EnergyPlus")], "engine must be one of"),
    "enabled not boolean": ([facts_stage(enabled="no")], "enabled must be true or false"),
    "no stages": ([], "non-empty list"),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_invalid_recipes_are_rejected_before_anything_runs(tmp_path, case):
    kpi_settings(tmp_path)
    stages, message = BAD[case]
    path = recipe(tmp_path, stages)
    with pytest.raises(ValueError) as error:
        run_recipe(path, tmp_path / "run")
    assert message in str(error.value)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("change, message", [
    (dict(schema_version="2.0"), "schema_version"),
    (dict(recipe_id="a b"), "run_id must be"),
    (dict(loops=[]), "unknown fields ['loops']"),
])
def test_recipe_header_is_strict(tmp_path, change, message):
    data = dict(schema_version="1.0", recipe_id="test", stages=[facts_stage()])
    data.update(change)
    path = write(tmp_path / "recipe.json", data)
    with pytest.raises(ValueError, match=None) as error:
        load_recipe(path)
    assert message in str(error.value)


def test_existing_output_is_never_overwritten(tmp_path):
    path = recipe(tmp_path, [facts_stage()])
    (tmp_path / "run").mkdir()
    with pytest.raises(FileExistsError):
        run_recipe(path, tmp_path / "run")


def test_duplicate_json_keys_are_rejected(tmp_path):
    path = tmp_path / "recipe.json"
    path.write_text('{"schema_version": "1.0", "recipe_id": "a", "recipe_id": "b", "stages": []}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_recipe(path)


def test_stage_types_and_statuses_are_those_of_the_plan():
    # WP9 types; later work packages add their own (WP10 weather and align, WP12 calibration).
    assert {"facts", "pipeline", "energy", "inverse", "kpi"} <= set(STAGE_TYPES)
    assert STATUSES == ("complete", "failed", "skipped", "not_run")


def test_shipped_schema_accepts_the_example_and_rejects_structural_errors():
    from dt_prototype.common.json_io import load_json
    from dt_prototype.validation import schema_errors
    example = ROOT / "configs" / "recipe_example.json"
    assert schema_errors(load_json(example), "recipe") == []
    assert load_recipe(example)["recipe_id"] == "forward_inverse_kpi_example"
    for case in ("unknown stage type", "unknown field", "missing field", "engine not offered", "enabled not boolean",
                 "no stages", "invalid id", "reference as a file field", "bind key not a dotted name"):
        stages = BAD[case][0]
        assert schema_errors(dict(schema_version="1.0", recipe_id="test", stages=stages), "recipe"), case
