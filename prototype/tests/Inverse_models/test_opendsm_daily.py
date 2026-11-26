"""WP7: opendsm_daily backend (daily aggregation, options, policy, real worker)."""
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.Inverse_models.acceptance import assess_run, load_policy
from dt_prototype.Inverse_models.adapters import load_dataset
from dt_prototype.Inverse_models.data import daily, load_json
from dt_prototype.Inverse_models.workflow import model_settings, run_inverse

ROOT = Path(__file__).resolve().parents[2]
WORKER = Path(os.environ.get("DT_OPENDSM_PYTHON", ROOT / ".venv-opendsm/Scripts/python.exe"))
SID = "synthetic-building/import"


def settings(observations=None):
    data = load_json(ROOT / "configs" / "inverse_daily_example.json")
    for key in ["observations", "weather"]:
        data["source"][key] = str((ROOT / "configs" / data["source"][key]).resolve())
    if observations is not None:
        data["source"]["observations"] = str(observations)
    data["opendsm_python"] = str(WORKER)
    return data


def run(tmp_path, config, name):
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return run_inverse(path, tmp_path / name)


@pytest.fixture(scope="module")
def dataset():
    return load_dataset(settings(), ROOT / "configs")


# --- main process ------------------------------------------------------------------

def test_hourly_energy_is_summed_to_complete_days_only(dataset, tmp_path):
    frame = daily(dataset, SID)
    hourly = dataset.observations[dataset.observations.series_id == SID]
    assert len(frame) == 730 and frame.duration_h.eq(24).all()
    first = frame.iloc[0]
    assert first.energy_kWh == pytest.approx(hourly.energy_kWh.iloc[:24].sum(), rel=1e-12)
    assert first.split == "train" and first.quality == "valid"
    assert (pd.DatetimeIndex(frame.interval_start).hour == 0).all()
    data = pd.read_csv(ROOT / "data/examples/inverse/synthetic_hourly.csv")
    data.loc[5, "quality"] = "missing"            # one missing hour on 1 January 2022
    data.loc[24 * 40 + 3, "split"] = "validation"  # one held-out hour inside a training day
    path = tmp_path / "changed.csv"
    data.to_csv(path, index=False)
    changed = daily(load_dataset(settings(path), ROOT / "configs"), SID)
    assert np.isnan(changed.energy_kWh.iloc[0]) and changed.quality.iloc[0] == "missing"
    assert changed.split.iloc[40] == "excluded" and np.isnan(changed.energy_kWh.iloc[40])
    np.testing.assert_allclose(changed.energy_kWh.iloc[1:40], frame.energy_kWh.iloc[1:40], rtol=1e-12)


def test_daily_observations_pass_through_and_civil_clock_is_refused(dataset, tmp_path):
    frame = daily(dataset, SID)
    rows = frame[["series_id", "interval_start", "interval_end", "energy_kWh", "split", "quality"]].copy()
    for key in ("interval_start", "interval_end"):
        rows[key] = pd.DatetimeIndex(rows[key]).strftime("%Y-%m-%d %H:%M:%S")
    path = tmp_path / "days.csv"
    rows.to_csv(path, index=False)
    again = daily(load_dataset(settings(path), ROOT / "configs"), SID)
    np.testing.assert_allclose(again.energy_kWh, frame.energy_kWh, rtol=1e-12)
    # A civil clock is refused even where it has no daylight-saving change.
    civil = load_dataset({**settings(), "clock": {"convention": "civil", "timezone": "Etc/GMT-1"}}, ROOT / "configs")
    with pytest.raises(ValueError, match="standard or UTC clock"):
        daily(civil, SID)


def test_daily_model_options():
    assert model_settings(["opendsm_daily"])[0]["model_id"] == "opendsm_daily"
    with pytest.raises(ValueError, match="daily does not use"):
        model_settings([{"backend": "opendsm_daily", "options": {"variant": "solar"}}])
    with pytest.raises(ValueError, match="seed integer"):
        model_settings([{"backend": "opendsm_daily", "options": {"seed": "1"}}])


def _policy(tmp_path, limits):
    policy = load_json(ROOT / "configs" / "measured_acceptance_policy.json")
    policy["maximum_CV_RMSE_pct"] = limits
    path = tmp_path / f"policy_{len(limits)}_{'_'.join(sorted(limits))}.json"
    path.write_text(json.dumps(policy), encoding="utf-8")
    return path


def test_policy_keeps_the_three_keys_and_accepts_an_optional_daily_limit(tmp_path):
    three = {"5p_monthly": 20, "opendsm_billing": 20, "opendsm_hourly": 35}
    assert set(load_policy(_policy(tmp_path, three))["maximum_CV_RMSE_pct"]) == set(three)
    assert load_policy(_policy(tmp_path, {**three, "opendsm_daily": 25}))["maximum_CV_RMSE_pct"]["opendsm_daily"] == 25
    with pytest.raises(ValueError):
        load_policy(_policy(tmp_path, {"5p_monthly": 20, "opendsm_daily": 25}))
    with pytest.raises(ValueError):
        load_policy(_policy(tmp_path, {**three, "towt": 10}))


# --- real worker -------------------------------------------------------------------

@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    if not WORKER.exists():
        pytest.skip("optional OpenDSM worker environment not installed; see requirements-opendsm.txt")
    tmp = tmp_path_factory.mktemp("opendsm_daily")
    return tmp, run(tmp, settings(), "fit")


@pytest.mark.opendsm
def test_real_daily_model_recovers_the_synthetic_load(fitted):
    _, out = fitted
    manifest = load_json(out / "manifest.json")
    assert manifest["status"] == "complete" and manifest["successful_models"] == 1
    metrics = pd.read_csv(out / "metrics.csv")
    validation = metrics[(metrics.split == "validation") & (metrics.resolution == "native")]
    assert len(validation) == 1 and validation.scored_observations.iloc[0] == 365
    assert validation.CV_RMSE_pct.iloc[0] < 15
    artifact = load_json(out / load_json(out / "model_index.json")["models"][0]["artifact"])
    assert artifact["payload"]["training"]["days"] == 365
    compatibility = artifact["payload"]["compatibility"]
    assert compatibility["patch_id"] == "opendsm-1.2.7-daily-real-eigen-v1"
    assert compatibility["real_eigen_calls"] > 0 and compatibility["complex_eigen_calls"] == 0


@pytest.mark.opendsm
def test_real_daily_holdout_targets_never_enter_training(fitted):
    tmp, reference = fitted
    # Edit the text of the held-out rows only: the daily model selection reacts to
    # last-digit changes, so the training rows must stay byte-identical.
    data = pd.read_csv(ROOT / "data/examples/inverse/synthetic_hourly.csv", dtype=str, keep_default_na=False)
    held = data.split == "validation"
    data.loc[held, "energy_kWh"] = [repr(float(value) * 10) for value in data.loc[held, "energy_kWh"]]
    path = tmp / "changed_validation.csv"
    data.to_csv(path, index=False)
    out = run(tmp, settings(path), "changed")
    a, b = pd.read_csv(reference / "predictions.csv"), pd.read_csv(out / "predictions.csv")
    np.testing.assert_allclose(a.predicted_energy_kWh, b.predicted_energy_kWh, rtol=1e-12, atol=1e-9)


@pytest.mark.opendsm
def test_real_daily_saved_model_reloads_without_targets(fitted):
    tmp, reference = fitted
    data = pd.read_csv(ROOT / "data/examples/inverse/synthetic_hourly.csv")
    data["energy_kWh"] = np.nan
    data["split"] = "predict"
    path = tmp / "features_only.csv"
    data.to_csv(path, index=False)
    config = settings(path)
    config.update(operation="predict", model_dir=str(reference))
    out = run(tmp, config, "predict")
    a, b = pd.read_csv(reference / "predictions.csv"), pd.read_csv(out / "predictions.csv")
    np.testing.assert_allclose(a.predicted_energy_kWh, b.predicted_energy_kWh, rtol=1e-12, atol=1e-9)
    assert b.observed_energy_kWh.isna().all()


@pytest.mark.opendsm
def test_real_daily_run_needs_a_daily_limit_in_the_policy(fitted, tmp_path):
    _, out = fitted
    three = {"5p_monthly": 20, "opendsm_billing": 20, "opendsm_hourly": 35}
    with pytest.raises(ValueError, match="opendsm_daily"):
        assess_run(out, _policy(tmp_path, three))
    result = assess_run(out, _policy(tmp_path, {**three, "opendsm_daily": 25}))
    assert result["status"] in {"accepted", "review_required"}
