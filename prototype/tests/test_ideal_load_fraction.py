"""WP16: optional convective fraction of the Dynamic_RC ideal loads (default 0.65 unchanged)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pandas as pd
import pytest

from dt_prototype import cli
from dt_prototype.common.project import ProjectInputs
from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig
from dt_prototype.Dynamic_RC.simulation.systems import IdealLoad
from dt_prototype.Energy_carriers.workflow import run_project
from dt_prototype.Monthly_SS_VBDD import VBOptions
from dt_prototype.preparation import load_setup, prepare_setup
from scripts.compare_runs import compare_runs

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "configs" / "parametric_example.json"


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    return prepare_setup(load_setup(SETUP), tmp_path_factory.mktemp("prepared") / "inputs", {})


def project_with(prepared: Path, folder: Path, **dynamic) -> Path:
    data = json.loads((prepared / "project.json").read_text(encoding="utf-8"))
    for key in [k for k, v in dynamic.items() if v is None]:
        data["dynamic"].pop(key, None)
        dynamic.pop(key)
    data["dynamic"].update(dynamic)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "project.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def energy_run(prepared: Path, project: Path, out: Path, model: str) -> Path:
    run_project(project, prepared / "energy.json", out, engine="Dynamic_RC", model=model, zone_mode="sum",
                vb_solar="direct", vb_options=VBOptions(), diagnostics="core", progress=lambda *a, **k: None)
    return out


@pytest.mark.parametrize("model", ["5R1C", "7R2C"])
def test_explicit_default_equals_the_absent_setting(tmp_path, prepared, model):
    absent = energy_run(prepared, project_with(prepared, tmp_path / "a"), tmp_path / "absent", model)
    explicit = energy_run(prepared, project_with(prepared, tmp_path / "b", ideal_load_convective_fraction=0.65),
                          tmp_path / "explicit", model)
    report = compare_runs(absent, explicit)
    assert report["status"] == "identical" and report["tables_compared"] > 0
    for folder in (absent, explicit):
        assert json.loads((folder / "manifest.json").read_text(encoding="utf-8"))[
            "ideal_load_convective_fraction"] == 0.65


def test_a_fully_convective_ideal_load_changes_the_loads(tmp_path, prepared):
    default = energy_run(prepared, project_with(prepared, tmp_path / "a"), tmp_path / "default", "5R1C")
    convective = energy_run(prepared, project_with(prepared, tmp_path / "b", ideal_load_convective_fraction=1.0),
                            tmp_path / "convective", "5R1C")
    a = pd.read_csv(default / "energy_annual.csv").zone_heating_kWh.sum()
    b = pd.read_csv(convective / "energy_annual.csv").zone_heating_kWh.sum()
    assert a != b
    assert json.loads((convective / "manifest.json").read_text(encoding="utf-8"))[
        "ideal_load_convective_fraction"] == 1.0


def test_dynamic_rc_command_records_the_resolved_fraction(tmp_path, prepared):
    cli.main(["Dynamic_RC", "--config", str(project_with(prepared, tmp_path / "a")), "--output",
              str(tmp_path / "absent"), "--model", "5R1C"])
    cli.main(["Dynamic_RC", "--config", str(project_with(prepared, tmp_path / "b", ideal_load_convective_fraction=0.9)),
              "--output", str(tmp_path / "set"), "--model", "5R1C"])
    resolved = [json.loads((tmp_path / name / "manifest.json").read_text(encoding="utf-8"))["resolved_engine_config"]
                ["ideal_load_convective_fraction"] for name in ("absent", "set")]
    assert resolved == [IdealLoad.convective_fraction, 0.9] and IdealLoad.convective_fraction == 0.65


@pytest.mark.parametrize("value, message", [
    (1.5, r"\[0, 1\]"), (-0.1, r"\[0, 1\]"), (True, r"\[0, 1\]"), ("0.8", r"\[0, 1\]"),
    (float("nan"), "non-finite JSON constant"),  # refused by the strict JSON reader first
])
def test_invalid_values_are_refused(tmp_path, prepared, value, message):
    data = json.loads((prepared / "project.json").read_text(encoding="utf-8"))
    data["dynamic"]["ideal_load_convective_fraction"] = value
    path = tmp_path / "project.json"
    path.write_text(json.dumps(data, allow_nan=True), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        ProjectInputs.load(path)
    if not isinstance(value, str) and value == value:
        with pytest.raises(ValueError, match=r"\[0, 1\]"):
            SimulationConfig(ideal_load_convective_fraction=value)


def test_the_setting_is_refused_with_plant_templates(tmp_path, prepared):
    path = project_with(prepared, tmp_path, plants=True, ideal_load_convective_fraction=1.0)
    with pytest.raises(ValueError, match="only with plants=false"):
        ProjectInputs.load(path)
    with pytest.raises(ValueError, match="only with plants=False"):
        SimulationConfig(plants=True, ideal_load_convective_fraction=1.0)
    assert SimulationConfig(plants=True).ideal_load_convective_fraction is None


@pytest.mark.bestest
@pytest.mark.parametrize("case_id", ["600", "900"])
@pytest.mark.parametrize("model", ["5R1C", "7R2C"])
def test_fraction_one_reproduces_the_bestest_template_route(tmp_path, case_id, model, drycold):
    """plants=false with fraction 1.0 equals the recorded convective-template values (S1, 1 step per hour)."""
    sys.path.insert(0, str(ROOT))
    from scripts.bestest.build_cases import build_case
    from scripts.bestest.run_cases import _simulate, metrics
    expected = pd.read_csv(ROOT / "data" / "bestest" / "expected_results.csv", dtype={"case_id": str})
    expected = expected[(expected.case_id == case_id) & (expected.input_set == "S1") & (expected.model == model)
                        & (expected.steps_per_hour == 1)].set_index("output").value
    initial, values = 20.0, None
    for number in (1, 2):  # the two passes of scripts/bestest/run_cases.py
        project = build_case(case_id, "S1", model, 1, drycold, tmp_path / f"pass{number}" / "inputs",
                             initial_temperature=initial, convective_system=False)
        data = json.loads(project.read_text(encoding="utf-8"))
        assert data["dynamic"]["plants"] is False
        data["dynamic"]["ideal_load_convective_fraction"] = 1.0
        project.write_text(json.dumps(data, indent=2), encoding="utf-8")
        frame = _simulate(project, tmp_path / f"pass{number}" / "run", model)
        values = metrics(frame, 1, False)
        initial = round(float(frame["operative_temperature"].iloc[-1]), 6)
    assert set(values) == set(expected.index)
    for output, (value, _) in values.items():
        assert value == pytest.approx(float(expected[output]), abs=1e-6), output
