"""WP12: calibration of global forward-model parameters against a meter series."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from dt_prototype import calibration as cal
from dt_prototype.Energy_carriers.workflow import run_project
from dt_prototype.Monthly_SS_VBDD import VBOptions
from dt_prototype.preparation import load_setup, prepare_setup
from dt_prototype.recipe import run_recipe

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "configs" / "parametric_example.json"
TRUTH = {"infiltration_ach": 0.8, "heating_setpoint_C": 21.0}
SERIES = {"1/gas": dict(source_type="simulated", source_id="synthetic_truth_run", building_id="1",
                        carrier="natural_gas", meter_boundary_id="natural_gas_import")}
REPRESENTATION = "sum_of_independent_zones"
HOLDOUT = ["2023-11", "2023-12"]


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def truth(tmp_path_factory):
    """The 'measured' series: a forward run with known parameters (monthly gas import)."""
    folder = tmp_path_factory.mktemp("truth")
    inputs = prepare_setup(load_setup(SETUP), folder / "inputs", TRUTH)
    run_project(inputs / "project.json", inputs / "energy.json", folder / "energy", engine="Monthly_SS",
                zone_mode="sum", vb_solar="direct", vb_options=VBOptions(), diagnostics="core",
                progress=lambda *a, **k: None)
    monthly = pd.read_csv(folder / "energy" / "energy_monthly.csv", dtype={"building_id": str})
    return monthly[monthly.representation == REPRESENTATION].sort_values("period_id")


def observations(truth, folder: Path, scale_holdout: float = 1.0) -> Path:
    rows = []
    for item in truth.itertuples():
        start = pd.Timestamp(item.period_id + "-01")
        factor = scale_holdout if item.period_id in HOLDOUT else 1.0
        rows.append(dict(series_id="1/gas", interval_start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                         interval_end=(start + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%dT%H:%M:%S"),
                         energy_kWh=repr(factor * item.imported_natural_gas_kWh)))
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(folder / "gas.csv", index=False)
    return folder / "gas.csv"


SIGNATURE_PARAMETERS = [
    dict(name="infiltration_ach", low=0.2, high=1.5, start=0.4, feature="heating_slope"),
    dict(name="heating_setpoint_C", low=17.0, high=24.0, start=19.5, feature="heating_change_point")]
SAMPLED_PARAMETERS = [dict(name="infiltration_ach", low=0.2, high=1.5, start=0.4),
                      dict(name="heating_setpoint_C", low=17.0, high=24.0, start=19.5)]


def config(folder: Path, measured: Path, **changes) -> Path:
    data = dict(schema_version="1.0", calibration_id="cal_test", method="signature", setup=str(SETUP),
                engine="Monthly_SS", diagnostics="core", representation=REPRESENTATION,
                measured=dict(observations=str(measured), clock={"convention": "standard", "timezone": "Etc/GMT-1"},
                              series=SERIES),
                parameters=copy.deepcopy(SIGNATURE_PARAMETERS), objective="cvrmse_monthly", budget=8,
                holdout_months=HOLDOUT, tolerance_pct=1.0,
                acceptance=dict(maximum_abs_NMBE_pct=5, maximum_CV_RMSE_pct=15, minimum_holdout_months=2))
    data.update(changes)
    for key in [key for key, value in data.items() if value is None]:
        data.pop(key)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "calibration.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def candidates(out: Path) -> pd.DataFrame:
    return pd.read_csv(out / "candidates.csv")


@pytest.fixture(scope="module")
def signature_run(tmp_path_factory, truth):
    folder = tmp_path_factory.mktemp("signature")
    before = {path: sha(path) for path in (SETUP, ROOT / "configs" / "example.json",
                                           ROOT / "configs" / "energy_example.json")}
    out = cal.calibrate(config(folder, observations(truth, folder)), folder / "out")
    return dict(folder=folder, out=out, before=before)


def test_signature_method_recovers_the_known_parameters(signature_run):
    manifest = json.loads((signature_run["out"] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete" and manifest["method"] == "signature"
    best = manifest["best"]
    assert best["values"]["infiltration_ach"] == pytest.approx(TRUTH["infiltration_ach"], rel=0.05)
    assert best["values"]["heating_setpoint_C"] == pytest.approx(TRUTH["heating_setpoint_C"], abs=0.5)
    assert best["train_cv_rmse_pct"] < 2.0
    table = candidates(signature_run["out"])
    start = table[table.candidate_id == "c001"].iloc[0]
    assert start.train_cv_rmse_pct > best["train_cv_rmse_pct"]
    assert manifest["forward_runs"] == len(table) <= manifest["budget"]


def test_frozen_snapshot_reproduces_the_best_run_and_sources_are_untouched(signature_run):
    out = signature_run["out"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    preparation = json.loads((out / "frozen" / "preparation.json").read_text(encoding="utf-8"))
    assert preparation["overrides"] == manifest["best"]["values"]
    assert manifest["frozen_run_reproduces_best"] is True
    assert (out / "frozen_run" / "energy_monthly.csv").is_file()
    assert {path: sha(path) for path in signature_run["before"]} == signature_run["before"]


def test_holdout_is_scored_after_selection_with_the_acceptance_limits(signature_run):
    holdout = json.loads((signature_run["out"] / "holdout.json").read_text(encoding="utf-8"))
    assert holdout["holdout_months_aligned"] == HOLDOUT and holdout["holdout"]["months"] == 2
    assert holdout["training"]["months"] == 10
    assert holdout["outcome"] == "accepted"


def test_holdout_values_never_change_the_ranking(tmp_path, truth, signature_run):
    folder = tmp_path / "shifted"
    measured = observations(truth, folder, scale_holdout=3.0)
    out = cal.calibrate(config(folder, measured), folder / "out")
    columns = [c for c in candidates(out).columns if c != "run"]
    pd.testing.assert_frame_equal(candidates(out)[columns], candidates(signature_run["out"])[columns])
    holdout = json.loads((out / "holdout.json").read_text(encoding="utf-8"))
    assert holdout["outcome"] == "rejected" and holdout["reasons"]


def test_budget_is_respected(tmp_path, truth):
    measured = observations(truth, tmp_path)
    out = cal.calibrate(config(tmp_path, measured, budget=2), tmp_path / "out")
    assert len(candidates(out)) == 2
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8"))["method_details"]["stop_reason"] == "budget"


@pytest.fixture(scope="module")
def sampled_runs(tmp_path_factory, truth):
    runs = []
    for name in ("first", "second"):
        folder = tmp_path_factory.mktemp(f"sampled_{name}")
        measured = observations(truth, folder)
        runs.append(cal.calibrate(config(folder, measured, method="sampled", seed=7, budget=5,
                                         parameters=copy.deepcopy(SAMPLED_PARAMETERS)), folder / "out"))
    return runs


def test_sampled_method_is_seeded_and_ranks_on_training_months(sampled_runs):
    first, second = (candidates(out) for out in sampled_runs)
    columns = [c for c in first.columns if c != "run"]
    pd.testing.assert_frame_equal(first[columns], second[columns])
    assert len(first) == 5 and first.candidate_id.iloc[0] == "start"
    assert set(first.sample_id) == {"start", "s000001", "s000002", "s000003", "s000004"}
    best = first.sort_values("rank").iloc[0]
    assert best.train_cv_rmse_pct == first.train_cv_rmse_pct.min()
    assert bool(best.within_tolerance)
    for item in SAMPLED_PARAMETERS:
        assert first[item["name"]].between(item["low"], item["high"]).all()
    manifest = json.loads((sampled_runs[0] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["method_details"]["sampler"]["bit_generator"] == "PCG64"
    assert manifest["frozen_run_reproduces_best"] is True


def _bad(tmp_path, truth, message, **changes):
    path = config(tmp_path, observations(truth, tmp_path), **changes)
    with pytest.raises(ValueError, match=message):
        cal.calibrate(path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("changes, message", [
    (dict(parameters=[dict(name="u_wall", low=0.1, high=1, start=0.5, feature="heating_slope")]), "not a study override"),
    (dict(parameters=[dict(name="infiltration_ach", low=0.2, high=1, start=0.5)]), "needs feature"),
    (dict(parameters=[dict(name="infiltration_ach", low=0.2, high=1, start=1.5, feature="heating_slope")]), "between"),
    (dict(parameters=[dict(name="infiltration_ach", low=1, high=0.2, start=0.5, feature="heating_slope")]), "between|below"),
    (dict(parameters=[dict(name="wwr", low=0.0, high=0.5, start=0.2, feature="heating_slope")]), "above 0"),
    (dict(parameters=[dict(name=n, low=0.05, high=1.0, start=0.5, feature=f) for n, f in
                      (("infiltration_ach", "heating_slope"), ("wwr", "heating_change_point"),
                       ("pv_roof_fraction", "base_load"), ("solar_thermal_roof_fraction", "cooling_slope"))]),
     "at most 3"),
    (dict(parameters=[dict(name="infiltration_ach", low=0.2, high=1, start=0.5, feature="heating_slope"),
                      dict(name="wwr", low=0.1, high=0.5, start=0.2, feature="heating_slope")]), "one parameter only"),
    (dict(seed=3), "sampled method only"),
    (dict(method="sampled", parameters=copy.deepcopy(SAMPLED_PARAMETERS)), "explicit seed"),
    (dict(method="sampled", seed=1), "signature method only"),
    (dict(method="annealing"), "method must be"),
    (dict(objective="rmse"), "objective must be"),
    (dict(budget=1), "budget"),
    (dict(holdout_months=["2023-13"]), "(?i)month|parse|date"),
    (dict(holdout_months=[]), "holdout_months"),
    (dict(acceptance=dict(maximum_abs_NMBE_pct=5, maximum_CV_RMSE_pct=15)), "no defaults"),
    (dict(engine="all"), "one forward engine"),
    (dict(model="5R1C"), "Dynamic_RC"),
    (dict(extra=1), "unknown fields"),
    (dict(setup=str(ROOT / "configs" / "nowhere.json")), "setup must be"),
])
def test_configuration_is_strict(tmp_path, truth, changes, message):
    _bad(tmp_path, truth, message, **changes)


def test_one_measured_series_only(tmp_path, truth):
    measured = observations(truth, tmp_path)
    two = dict(SERIES, **{"1/el": dict(SERIES["1/gas"], carrier="electricity", meter_boundary_id="electricity_grid_import")})
    path = config(tmp_path, measured)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["measured"]["series"] = two
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one series"):
        cal.calibrate(path, tmp_path / "out")


def test_calibrate_stage_in_a_recipe(tmp_path, truth):
    measured = observations(truth, tmp_path)
    path = config(tmp_path, measured, budget=2)
    data = json.loads(path.read_text(encoding="utf-8"))
    (tmp_path / "sub").mkdir()
    data["setup"] = os.path.relpath(SETUP, tmp_path / "sub")  # relative path, made absolute by the recipe
    (tmp_path / "sub" / "calibration.json").write_text(json.dumps(data), encoding="utf-8")
    recipe = dict(schema_version="1.0", recipe_id="calibration",
                  stages=[dict(id="calibrate", type="calibrate", config="sub/calibration.json")])
    (tmp_path / "recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    out = run_recipe(tmp_path / "recipe.json", tmp_path / "run")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete", manifest["stages"][0].get("error")
    resolved = json.loads((out / "_recipe" / "calibrate.json").read_text(encoding="utf-8"))
    assert Path(resolved["setup"]).is_absolute() and Path(resolved["measured"]["observations"]).is_absolute()
    assert (out / "calibrate" / "frozen" / "project.json").is_file()


def test_too_few_training_months_are_refused_before_any_run(tmp_path, truth):
    _bad(tmp_path, truth, "fewer than 6 training months",
         holdout_months=[f"2023-{m:02d}" for m in range(1, 8)])


def test_a_failing_run_marks_the_calibration_failed(tmp_path, truth):
    measured = observations(truth, tmp_path)
    path = config(tmp_path, measured, representation="no_such_representation")
    with pytest.raises(ValueError, match="no rows for model"):
        cal.calibrate(path, tmp_path / "out")
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed" and "no rows for model" in manifest["error"]
