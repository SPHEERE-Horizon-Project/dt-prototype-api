"""WP8: inverse and M&V KPIs (E2, E3, E4, E5, E6, C4, EC4, OR5, R5)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.Inverse_models.data import load_json
from dt_prototype.Inverse_models.workflow import run_inverse
from dt_prototype.postprocessing import mv_statistics as stats
from dt_prototype.postprocessing.engine import calculate

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
BILLS = ROOT / "data" / "examples" / "inverse" / "synthetic_billing.csv"

# ASHRAE Guideline 14-2023, Annex B, Table B-1 (baseline and postretrofit months).
B1_BASE_OBS = [376, 311, 239, 186, 111, 96, 99, 104, 107, 131, 181, 187]
B1_BASE_PRED = [377.4, 300.8, 239.8, 192.0, 108.7, 101.5, 101.5, 101.5, 101.5, 121.9, 189.5, 192.0]
B1_POST_OBS = [294, 244, 252, 148, 86, 72, 73, 77, 91, 85, 168, 285]
B1_POST_PRED = [315.6, 270.3, 268.6, 161.5, 101.5, 101.5, 101.5, 101.5, 101.5, 101.5, 179.6, 300.8]


# --- statistics ------------------------------------------------------------------

def test_t_quantiles_match_scipy():
    reference = pd.read_csv(ROOT / "tests" / "fixtures" / "t_quantiles.csv", comment="#")
    for item in reference.itertuples():
        assert stats.t_quantile(item.q, item.dof) == pytest.approx(item.t, abs=1e-9, rel=1e-10)
    assert stats.t_quantile(0.025, 10) == pytest.approx(-2.2281388519649385, abs=1e-9)


def test_annex_b_example_is_reproduced():
    assert sum(B1_BASE_OBS) == 2128 and sum(B1_POST_OBS) == 1875
    assert sum(B1_POST_PRED) == pytest.approx(2105.4, abs=1e-9)
    residuals = np.array(B1_BASE_OBS) - np.array(B1_BASE_PRED)
    annex = stats.savings_uncertainty(residuals=residuals, observed_baseline=B1_BASE_OBS, n_parameters=2,
                                      reporting_predicted=B1_POST_PRED, reporting_observed=B1_POST_OBS,
                                      confidence=0.95, t_convention="annex_b_example")
    # Annex: MSE 40.07 (from unrounded residuals), t 2.634, dE_save 77.8, fractional 34 %.
    assert annex["mse"] == pytest.approx(40.07, abs=0.05)
    assert annex["t"] == pytest.approx(2.634, abs=5e-4)
    assert annex["savings"] == pytest.approx(230.4, abs=1e-9)
    assert annex["savings_fraction"] == pytest.approx(0.109, abs=5e-4)
    assert annex["absolute_uncertainty"] == pytest.approx(77.8, abs=0.1)
    assert round(100 * annex["fractional_uncertainty"]) == 34
    standard = stats.savings_uncertainty(residuals=residuals, observed_baseline=B1_BASE_OBS, n_parameters=2,
                                         reporting_predicted=B1_POST_PRED, reporting_observed=B1_POST_OBS)
    assert standard["t"] == pytest.approx(2.2281, abs=1e-4)
    assert standard["absolute_uncertainty"] == pytest.approx(annex["absolute_uncertainty"] * 2.2281 / 2.6338,
                                                             rel=1e-3)


def test_autocorrelation_correction_by_hand():
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 1, 400)
    residuals = np.empty(400)
    residuals[0] = noise[0]
    for i in range(1, 400):
        residuals[i] = 0.7 * residuals[i - 1] + noise[i]
    rho = stats.lag1_autocorrelation(residuals)
    assert rho == pytest.approx(np.corrcoef(residuals[:-1], residuals[1:])[0, 1], rel=1e-12)
    baseline = 50 + residuals
    out = stats.savings_uncertainty(residuals=residuals, observed_baseline=baseline, n_parameters=3,
                                    reporting_predicted=np.full(100, 50.0), reporting_observed=np.full(100, 45.0),
                                    correct_autocorrelation=True)
    n_eff = 400 * (1 - rho) / (1 + rho)
    mse = float(np.sum(residuals ** 2)) / (n_eff - 3)
    t = stats.t_quantile(0.975, n_eff - 3)
    expected = 1.26 * t * math.sqrt(mse * (1 + 2 / n_eff) * 100) / (100 * baseline.mean() * 0.1)
    assert out["n_effective"] == pytest.approx(n_eff, rel=1e-12)
    assert out["fractional_uncertainty"] == pytest.approx(expected, rel=1e-12)
    plain = stats.savings_uncertainty(residuals=residuals, observed_baseline=baseline, n_parameters=3,
                                      reporting_predicted=np.full(100, 50.0), reporting_observed=np.full(100, 45.0))
    assert out["fractional_uncertainty"] > plain["fractional_uncertainty"]
    negative = stats.savings_uncertainty(residuals=np.tile([1.0, -1.0], 20), observed_baseline=np.full(40, 10.0),
                                         n_parameters=1, reporting_predicted=[10.0], reporting_observed=[9.0],
                                         correct_autocorrelation=True)
    assert negative["rho"] < 0 and negative["n_effective"] == 40  # no correction below zero


# --- synthetic M&V end to end ------------------------------------------------------

def _inverse_config(observations, operation="fit", model_dir=None, meter="electricity_grid_import",
                    timezone="Etc/GMT-1"):
    config = load_json(ROOT / "configs" / "inverse_5p_example.json")
    config["source"]["observations"] = str(observations)
    config["source"]["weather"] = str(ROOT / "data/examples/inverse/synthetic_weather.csv")
    config["source"]["series"]["synthetic-building/import"]["meter_boundary_id"] = meter
    config["clock"]["timezone"] = timezone
    config["operation"] = operation
    if model_dir is not None:
        config["model_dir"] = str(model_dir)
        config.pop("models", None)
    return config


def _run(folder: Path, name: str, config: dict) -> Path:
    path = folder / f"{name}.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return run_inverse(path, folder / name)


@pytest.fixture(scope="module")
def mv_case(tmp_path_factory):
    folder = tmp_path_factory.mktemp("mv")
    bills = pd.read_csv(BILLS, dtype=str, keep_default_na=False)
    baseline = bills[bills.split == "train"]
    baseline.to_csv(folder / "baseline.csv", index=False)
    fit = _run(folder, "fit", _inverse_config(folder / "baseline.csv"))
    reporting = bills[bills.split == "validation"].copy()
    reporting["energy_kWh"] = [repr(float(v) * 0.9) for v in reporting.energy_kWh]  # a 10 % saving
    reporting["split"] = "test"
    reporting.to_csv(folder / "reporting.csv", index=False)
    report = _run(folder, "report", _inverse_config(folder / "reporting.csv", "evaluate", fit))
    normal = bills[bills.split == "validation"].copy()
    normal["energy_kWh"] = ""
    normal["split"] = "predict"
    normal.to_csv(folder / "normal.csv", index=False)
    normalisation = _run(folder, "normal", _inverse_config(folder / "normal.csv", "predict", fit))
    return folder, fit, report, normalisation


def _settings(folder, fit, report=None, normalisation=None, mv=None, select=None):
    runs = [dict(run_id="fit", results=str(fit), role="fit")]
    if report is not None:
        runs.append(dict(run_id="report", results=str(report), role="reporting", baseline="fit"))
    if normalisation is not None:
        runs.append(dict(run_id="normal", results=str(normalisation), role="normalisation", baseline="fit"))
    data = dict(schema_version="1.0", settings_id="mv", catalogue=str(CATALOGUE),
                select=select or ["E2", "E3:mv", "E4", "E5", "E6", "C4:mv", "EC4", "OR5", "R5"],
                area_basis="net_conditioned_area_m2", sources=dict(inverse_runs=runs),
                mv=mv if mv is not None else {"emission_factor_kgCO2e_per_kWh": 0.25, "energy_price_per_kWh": 0.2,
                                              "currency": "EUR", "metered_to_heat_factor": 0.9})
    path = folder / "settings.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def one(kpis, kpi_id, variant, **where):
    rows = kpis[(kpis.kpi_id == kpi_id) & (kpis.variant == variant)]
    for key, value in where.items():
        rows = rows[rows[key] == value]
    assert len(rows) == 1, (kpi_id, variant, len(rows))
    return rows.iloc[0]


def test_step_saving_sign_and_scaled_values(mv_case):
    folder, fit, report, normalisation = mv_case
    _, _, kpis, coverage, _ = calculate(_settings(folder, fit, report, normalisation))
    predictions = pd.read_csv(report / "predictions.csv")
    counterfactual, observed = predictions.predicted_energy_kWh.sum(), predictions.observed_energy_kWh.sum()
    e3 = one(kpis, "E3", "mv")
    assert float(e3.value) == pytest.approx(100 * (counterfactual - observed) / counterfactual, rel=1e-12)
    assert float(e3.value) > 0 and e3.baseline_run_id == "fit" and e3.building_id == "synthetic-building"
    assert float(one(kpis, "C4", "mv").value) == pytest.approx(0.25 * (counterfactual - observed), rel=1e-12)
    ec4 = one(kpis, "EC4", "mv")
    assert float(ec4.value) == pytest.approx(0.2 * (counterfactual - observed), rel=1e-12) and ec4.unit == "EUR"
    normal = pd.read_csv(normalisation / "predictions.csv")
    assert float(one(kpis, "E2", "mv").value) == pytest.approx(normal.predicted_energy_kWh.sum(), rel=1e-12)
    assert set(coverage[coverage.kpi_id.isin(["E2", "E3", "C4", "EC4", "R5", "OR5"])
                        & (coverage.variant.str.contains("mv|g14|residual"))].outcome) == {"computed"}


def test_more_energy_than_the_counterfactual_is_a_negative_saving(mv_case, tmp_path):
    folder, fit, _, _ = mv_case
    bills = pd.read_csv(BILLS, dtype=str, keep_default_na=False)
    reporting = bills[bills.split == "validation"].copy()
    reporting["energy_kWh"] = [repr(float(v) * 1.1) for v in reporting.energy_kWh]
    reporting["split"] = "test"
    reporting.to_csv(tmp_path / "more.csv", index=False)
    report = _run(tmp_path, "more", _inverse_config(tmp_path / "more.csv", "evaluate", fit))
    _, _, kpis, _, _ = calculate(_settings(tmp_path, fit, report))
    assert float(one(kpis, "E3", "mv").value) < 0


def test_fit_parameters_and_metrics(mv_case):
    folder, fit, report, _ = mv_case
    _, _, kpis, _, _ = calculate(_settings(folder, fit, report))
    index = load_json(fit / "model_index.json")
    parameters = load_json(fit / index["models"][0]["artifact"])["payload"]["parameters"]
    e5 = one(kpis, "E5", "metered_energy_basis")
    assert float(e5.value) == pytest.approx(parameters["beta_heating_kWh_day_K"] * 1000 / 24, rel=1e-12)
    assert e5.status == "metered_energy_basis"
    assert float(one(kpis, "E5", "heat_basis").value) == pytest.approx(float(e5.value) * 0.9, rel=1e-12)
    assert float(one(kpis, "E6", "heating_change_point").value) == parameters["heating_change_point_C"]
    metrics = pd.read_csv(fit / "metrics.csv")
    expected = metrics[(metrics.split == "train") & (metrics.resolution == "native")].CV_RMSE_pct.iloc[0]
    assert float(one(kpis, "E4", "inverse_fit", period="train", resolution="native").value) == pytest.approx(expected)
    nmbe = metrics[(metrics.split == "train") & (metrics.resolution == "native")].NMBE_pct.iloc[0]
    assert float(one(kpis, "E4", "inverse_fit_nmbe", period="train", resolution="native").value) == pytest.approx(nmbe)


def test_normalised_residuals_and_savings_uncertainty(mv_case):
    folder, fit, report, _ = mv_case
    _, _, kpis, _, _ = calculate(_settings(folder, fit, report))
    train = pd.read_csv(fit / "predictions.csv")
    sigma = train[train.split == "train"].residual_energy_kWh.std(ddof=1)
    reporting = pd.read_csv(report / "predictions.csv")
    scores = kpis[(kpis.kpi_id == "OR5") & (kpis.source_run_id == "report")].sort_values("period")
    np.testing.assert_allclose(scores.value.astype(float), reporting.residual_energy_kWh / sigma, rtol=1e-12)
    parameters = load_json(fit / load_json(fit / "model_index.json")["models"][0]["artifact"])["payload"]["parameters"]
    p = 1 + int(parameters["beta_heating_kWh_day_K"] != 0) + int(parameters["beta_cooling_kWh_day_K"] != 0)
    hand = stats.savings_uncertainty(residuals=train.residual_energy_kWh, observed_baseline=train.observed_energy_kWh,
                                     n_parameters=p, reporting_predicted=reporting.predicted_energy_kWh,
                                     reporting_observed=reporting.observed_energy_kWh)
    assert float(one(kpis, "R5", "g14_2023").value) == pytest.approx(100 * hand["fractional_uncertainty"], rel=1e-12)
    assert float(one(kpis, "R5", "g14_2023_absolute").value) == pytest.approx(hand["absolute_uncertainty"], rel=1e-12)
    assert hand["rho"] == 0.0  # monthly data: no autocorrelation correction by default


def test_missing_settings_and_runs_are_reported(mv_case):
    folder, fit, _, _ = mv_case
    _, _, _, coverage, _ = calculate(_settings(folder, fit, mv={}))
    outcomes = dict(zip(coverage.kpi_id + ":" + coverage.variant, zip(coverage.outcome, coverage.reason)))
    assert outcomes["E3:mv"][0] == "missing_stream" and "reporting" in outcomes["E3:mv"][1]
    assert outcomes["E5:heat_basis"][0] == "missing_stream"
    assert outcomes["E5:metered_energy_basis"][0] == "computed"


def test_failed_inverse_run_is_refused(mv_case, tmp_path):
    folder, fit, _, _ = mv_case
    bills = pd.read_csv(BILLS, dtype=str, keep_default_na=False)
    reporting = bills[bills.split == "validation"].copy()
    reporting["split"] = "test"
    reporting.to_csv(tmp_path / "r.csv", index=False)
    config = _inverse_config(tmp_path / "r.csv", "evaluate", fit, meter="natural_gas_import")
    path = tmp_path / "r.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    report = tmp_path / "report"
    try:  # the inverse workflow already refuses a saved model with another meter boundary
        run_inverse(path, report)
    except Exception:
        pass
    with pytest.raises(ValueError, match="complete"):
        calculate(_settings(tmp_path, fit, report))


@pytest.mark.parametrize("field, value, message", [
    ("meter_boundary_id", "natural_gas_import", "meter boundary"),
    ("clock", {"convention": "standard", "timezone": "Etc/GMT-2"}, "clock"),
])
def test_reporting_run_with_other_identity_or_clock_is_rejected(mv_case, tmp_path, field, value, message):
    import shutil
    folder, fit, report, _ = mv_case
    copy = tmp_path / "report"
    shutil.copytree(report, copy)
    manifest = load_json(copy / "manifest.json")
    if field == "clock":
        manifest["clock"] = value
    else:
        for series in manifest["series"].values():
            series[field] = value
    (copy / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        calculate(_settings(tmp_path, fit, copy))


def test_reporting_run_must_use_the_fit_models(mv_case, tmp_path):
    folder, fit, report, _ = mv_case
    bills = pd.read_csv(folder / "baseline.csv", dtype=str, keep_default_na=False)
    bills["energy_kWh"] = [repr(float(v) * 1.05) for v in bills.energy_kWh]
    bills.to_csv(tmp_path / "other.csv", index=False)
    other = _run(tmp_path, "other_fit", _inverse_config(tmp_path / "other.csv"))
    runs = [dict(run_id="fit", results=str(other), role="fit"),
            dict(run_id="report", results=str(report), role="reporting", baseline="fit")]
    data = json.loads(_settings(tmp_path, fit, report).read_text())
    data["sources"]["inverse_runs"] = runs
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="saved models"):
        calculate(path)


@pytest.mark.parametrize("mv, message", [
    ({"t_convention": "excel"}, "t_convention"), ({"confidence": 1.2}, "confidence"),
    ({"energy_price_per_kWh": 0.2}, "currency"), ({"colour": 1}, "unknown"),
])
def test_mv_settings_rejections(mv_case, mv, message):
    folder, fit, _, _ = mv_case
    with pytest.raises(ValueError, match=message):
        calculate(_settings(folder, fit, mv=mv))
