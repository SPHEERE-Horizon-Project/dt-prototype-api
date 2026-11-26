"""Contract, analytic and end-to-end checks for the lean workflow additions."""
from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.solvers import ENGINE_CHOICES, comparison_selections, get_solver
from dt_prototype.Dynamic_RC.postprocessing.kpi import portfolio_coincident_peaks
from dt_prototype.preparation import write_json
from dt_prototype import study
from scripts.postprocess_energy import annual_import, attach_areas, paired_savings, postprocess
from scripts.sample_study import sample_rows, generate_study

ROOT = Path(__file__).resolve().parents[1]


def sampling():
    settings = json.loads((ROOT / "configs/sampling_example.json").read_text())
    settings["study_template"] = str(ROOT / "configs/study_quick.json")
    return settings


def months(value=10, bid="001"):
    return pd.DataFrame(dict(building_id=bid, model="Monthly_SS", representation="native_single_zone",
                             resolution="monthly", period_id=[f"2023-{m:02d}" for m in range(1, 13)],
                             grid_import_kWh=value))


def test_catalogue_preserves_historical_case_order_and_distinct_comparison_scopes():
    thermal = comparison_selections(energy=False)
    energy = comparison_selections(energy=True)
    assert [(s.engine, s.model) for s in thermal] == [
        ("Dynamic_RC", "5R1C"), ("Dynamic_RC", "7R2C"), ("Monthly_SS", None),
        ("Monthly_SS_simplified", None), ("Monthly_SS_VBDD", None)]
    assert energy[:5] == thermal and len(energy) == 7
    assert energy[-2].solar == "temperature_linear" and energy[-1].utilisation == "fixed"
    assert get_solver("Monthly_SS_simplified").supports_collapse
    assert not get_solver("Dynamic_RC").supports_collapse
    schema = json.loads((ROOT / "src/dt_prototype/schemas/v1/pipeline.schema.json").read_text())
    energy_schema = schema["oneOf"][1]["properties"]["energy"]["properties"]
    assert energy_schema["engine"]["enum"] == list(ENGINE_CHOICES)
    assert energy_schema["diagnostics"]["enum"] == ["full", "core"]
    assert set(ENGINE_CHOICES) == study.ENGINES


def test_sampling_is_reproducible_paired_and_prefix_stable():
    config = sampling()
    samples, rows, audit = sample_rows(config)
    assert (samples, rows, audit) == sample_rows(config)
    assert len(samples) == 3 and len(rows) == 6 and audit["rejected"] == 0
    for baseline, alternative in zip(rows[::2], rows[1::2]):
        for field in ("sample_id", "infiltration_ach", "wwr"):
            assert baseline[field] == alternative[field]
        assert baseline["heating_setpoint_C"] == 20 and alternative["heating_setpoint_C"] == 19
    config["sample_count"] = 5
    assert sample_rows(config)[0][:3] == samples
    assert all(.3 <= s["infiltration_ach"] < .6 and .2 <= s["wwr"] < .35 for s in samples)


def test_sampling_constraints_are_explicit_and_budgeted():
    config = sampling()
    config["parameters"] = {
        "heating_setpoint_C": {"distribution": "uniform", "low": 18, "high": 25},
        "cooling_setpoint_C": {"distribution": "uniform", "low": 20, "high": 27}}
    config["scenarios"] = [{"scenario_id": "a", "profile_id": "house"}]
    config["constraints"] = [{"left": "heating_setpoint_C", "op": "<", "right": "cooling_setpoint_C"}]
    samples, _, _ = sample_rows(config)
    assert all(s["heating_setpoint_C"] < s["cooling_setpoint_C"] for s in samples)
    config["constraints"][0]["right"] = "heating_setpoint_C"
    config["max_attempts"] = 4
    with pytest.raises(ValueError, match="budget exhausted"):
        sample_rows(config)


def test_integer_and_choice_sampling_keep_discrete_domains():
    config = sampling()
    config["parameters"] = {"zone_count": {"distribution": "integer", "low": 1, "high": 3},
                            "n_floors": {"distribution": "choice", "values": [3, 6, 9]}}
    config["sample_count"] = 20
    config["scenarios"] = [{"scenario_id": "a", "profile_id": "house"}]
    samples, _, _ = sample_rows(config)
    assert {s["zone_count"] for s in samples} <= {1, 2, 3}
    assert {s["n_floors"] for s in samples} <= {3, 6, 9}
    assert all(type(s["zone_count"]) is int and type(s["n_floors"]) is int for s in samples)


@pytest.mark.parametrize("change", [
    lambda c: c.update(seed=True), lambda c: c.update(sample_count=0),
    lambda c: c["parameters"].update(unknown={"distribution": "uniform", "low": 0, "high": 1}),
    lambda c: c["parameters"]["wwr"].update(high=float("nan")),
    lambda c: c["scenarios"][0]["overrides"].update(wwr=.5),
    lambda c: c["scenarios"][1].update(scenario_id="BASELINE"),
])
def test_invalid_sampling_design_rejected(change):
    config = sampling()
    change(config)
    with pytest.raises(ValueError):
        sample_rows(config)


def test_generated_study_uses_existing_runner_preflight_and_preserves_sources(tmp_path):
    config = sampling()
    config["sample_count"] = 1
    source = tmp_path / "sampling.json"
    write_json(source, config)
    before = source.read_bytes()
    generated = generate_study(source, tmp_path / "generated")
    path, settings, _, rows = study.load_study(generated / "study.json")
    assert len(rows) == 2
    for row in rows:
        recipe, _ = study.resolve_job(path, settings, row)
        attempt = tmp_path / row["run_id"]
        attempt.mkdir()
        state, _ = study.execute_job(recipe, attempt, prepare_only=True)
        assert state == "prepared"
        assert json.loads((attempt / "preflight.json").read_text())["status"] == "passed"
    assert source.read_bytes() == before
    with pytest.raises(FileExistsError):
        generate_study(source, generated)


def test_annual_intensity_and_paired_savings_are_hand_calculable():
    frame = pd.concat([months(10, "001"), months(30, "002")])
    areas = pd.DataFrame(dict(building_id=["001", "002"], floor_area_m2=[10., 90.]))
    annual = attach_areas(annual_import(frame), areas)
    assert annual.grid_import_kWh.tolist() == [120, 360]
    assert annual.building_id.tolist() == ["001", "002"]
    from scripts.postprocess_energy import _records
    run = dict(run_id="base", scenario_id="baseline")
    records = pd.DataFrame(_records(annual, run))
    portfolio = records[(records.scope == "portfolio") & (records.kpi_id == "grid_import_intensity")]
    assert portfolio.value.item() == 4.8  # total E / total area, not mean(12, 4)
    alternative = annual.copy()
    alternative["grid_import_kWh"] *= .75
    savings = pd.DataFrame(paired_savings(annual, alternative, run, dict(run_id="alt", scenario_id="retrofit")))
    assert savings[savings.kpi_id == "grid_import_savings_pct"].value.eq(25).all()


@pytest.mark.parametrize("bad", [lambda f: f.iloc[:-1], lambda f: pd.concat([f, f.iloc[:1]]),
                                      lambda f: f.assign(grid_import_kWh=np.nan),
                                      lambda f: f.assign(grid_import_kWh=-1)])
def test_incomplete_or_ambiguous_energy_rejected(bad):
    with pytest.raises(ValueError):
        annual_import(bad(months()))


@pytest.mark.parametrize("areas", [
    pd.DataFrame(dict(building_id=["different"], floor_area_m2=[10.])),
    pd.DataFrame(dict(building_id=["001"], floor_area_m2=[0.])),
    pd.DataFrame(dict(building_id=["001", "001"], floor_area_m2=[10., 10.])),
])
def test_missing_or_ambiguous_area_rejected(areas):
    with pytest.raises(ValueError):
        attach_areas(annual_import(months()), areas)


def test_zero_baseline_is_undefined_percentage_and_negative_savings_are_retained():
    area = pd.DataFrame(dict(building_id=["001"], floor_area_m2=[10.]))
    baseline = attach_areas(annual_import(months(0)), area)
    alternative = attach_areas(annual_import(months(1)), area)
    a, b = dict(run_id="base", scenario_id="base"), dict(run_id="alt", scenario_id="alt")
    result = pd.DataFrame(paired_savings(baseline, alternative, a, b))
    assert result[result.kpi_id == "grid_import_savings"].value.eq(-12).all()
    assert result[result.kpi_id == "grid_import_savings_pct"].value.isna().all()
    assert result[result.kpi_id == "grid_import_savings_pct"].status.eq("undefined_zero_baseline").all()
    with pytest.raises(ValueError, match="sample_id"):
        paired_savings(baseline, alternative, {**a, "sample_id": "s1"}, {**b, "sample_id": "s2"})
    with pytest.raises(ValueError, match="identical"):
        paired_savings(baseline, alternative.assign(model="other"), a, b)


def _export(tmp, name, energy):
    folder = tmp / name
    folder.mkdir()
    months(energy).to_csv(folder / "energy_monthly.csv", index=False)
    write_json(folder / "manifest.json", dict(status="complete", thermal_boundary="sensible", excluded_services=[],
        input_hashes={"weather_epw": "same-weather"}, energy_config_sha256="config-hash",
        cases=[dict(building_id="001", model="Monthly_SS", representation="native_single_zone")]))
    return folder


def test_postprocessing_cli_contract_snapshots_criteria_and_rejects_boundary_drift(tmp_path):
    a, b = _export(tmp_path, "base", 10), _export(tmp_path, "alt", 8)
    (tmp_path / "areas.csv").write_text("building_id,floor_area_m2\n001,100\n")
    criteria = dict(schema_version="1.0", criteria_id="example", area_basis="conditioned_net_floor_area_m2",
                    floor_areas="areas.csv", runs=[dict(run_id=name, scenario_id=name, results=name, model="Monthly_SS",
                    representations=["native_single_zone"]) for name in ("base", "alt")],
                    pairs=[dict(baseline="base", alternative="alt")])
    source = tmp_path / "criteria.json"
    write_json(source, criteria)
    out = postprocess(source, tmp_path / "kpis")
    result = pd.read_csv(out / "kpis.csv", dtype={"building_id": str}, keep_default_na=False)
    assert "001" in result.building_id.tolist()
    assert result[(result.scope == "portfolio") & (result.kpi_id == "grid_import_savings")].value.item() == 24
    assert json.loads((out / "postprocessing.json").read_text())["source_hashes"]
    with pytest.raises(FileExistsError):
        postprocess(source, out)
    manifest = json.loads((b / "manifest.json").read_text())
    manifest["input_hashes"]["weather_epw"] = "different-weather"
    write_json(b / "manifest.json", manifest)
    with pytest.raises(ValueError, match="identical weather"):
        postprocess(source, tmp_path / "bad-weather")
    manifest["status"] = "failed"
    write_json(b / "manifest.json", manifest)
    with pytest.raises(ValueError, match="complete shared-energy"):
        postprocess(source, tmp_path / "bad-status")
    manifest.update(status="complete", cases=manifest["cases"] + [
        dict(building_id="002", model="Monthly_SS", representation="native_single_zone")])
    write_json(b / "manifest.json", manifest)
    with pytest.raises(ValueError, match="coverage"):
        postprocess(source, tmp_path / "missing-building")


def test_coincident_peaks_differ_from_sum_of_individual_peaks():
    index = pd.date_range("2023-01-01", periods=2, freq="h")
    a = pd.DataFrame(dict(heating_load=[10000, 0], cooling_load=[0, -3000]), index=index)
    b = pd.DataFrame(dict(heating_load=[0, 10000], cooling_load=[-5000, 0]), index=index)
    result = portfolio_coincident_peaks({"a": a, "b": b})
    assert result == {"coincident_peak_heating_kw": 10., "coincident_peak_cooling_kw": 5.}
    assert a.heating_load.max() / 1000 + b.heating_load.max() / 1000 == 20
    with pytest.raises(ValueError, match="identical clocks"):
        portfolio_coincident_peaks({"a": a, "b": b.set_axis(index + pd.Timedelta(hours=1))})


@pytest.mark.parametrize("change", [lambda f: f.assign(heating_load=np.nan),
                                       lambda f: f.assign(cooling_load=1),
                                       lambda f: f.set_axis([f.index[0], f.index[0]])])
def test_coincident_peak_rejects_invalid_signs_missingness_or_clocks(change):
    frame = pd.DataFrame(dict(heating_load=[1., 2.], cooling_load=[0., -1.]),
                         index=pd.date_range("2023-01-01", periods=2, freq="h"))
    with pytest.raises(ValueError):
        portfolio_coincident_peaks({"a": change(frame)})


def test_core_diagnostics_preserve_primary_results_and_skip_sensitivity(tmp_path, monkeypatch):
    from dt_prototype.Energy_carriers import workflow
    full = workflow.run_project(ROOT / "configs/example.json", ROOT / "configs/energy_example.json", tmp_path / "full",
                                engine="Monthly_SS", progress=lambda *a, **k: None)
    def forbidden(*a, **k):
        raise AssertionError("Sensitivity configuration must not be built in core mode")
    monkeypatch.setattr(workflow, "linear_sensitivity", forbidden)
    core = workflow.run_project(ROOT / "configs/example.json", ROOT / "configs/energy_example.json", tmp_path / "core",
                                engine="Monthly_SS", diagnostics="core", progress=lambda *a, **k: None)
    assert not (core / "figures").exists() and not (core / "linear_sensitivity_annual.csv").exists()
    for name in ["energy_monthly.csv", "energy_annual.csv", "service_annual.csv", "zone_service_annual.csv",
                 "thermal_zone_monthly.csv", "pv_matching_diagnostics.csv"]:
        pd.testing.assert_frame_equal(pd.read_csv(full / name), pd.read_csv(core / name), check_exact=True)
    manifest = json.loads((core / "manifest.json").read_text())
    assert manifest["status"] == "complete" and manifest["command"]["diagnostics"] == "core"
    assert manifest["validation"]["maximum_interval_balance_residual_kWh"] < 1e-6
