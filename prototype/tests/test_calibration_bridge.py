"""Bridge calibration (B1 + B2): physical parameters from meters through the tool's own monthly balance.

Truths are forward runs with known parameters; measured years other than the example's 2023 are
seeded perturbations of the example EPW written in tmp_path (never committed).
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype import calibration as cal
from dt_prototype.calibration_bridge import estimate as est
from dt_prototype.calibration_bridge import extract as ex
from dt_prototype.postprocessing.mv_statistics import f_quantile
from dt_prototype.preparation import load_setup

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "configs" / "parametric_example.json"
EPW = ROOT / "data" / "examples" / "ITA_Venezia-Tessera.161050_IGDG.epw"
TRUTH = {"infiltration_ach": 0.8, "heating_setpoint_C": 21.0}
GAS = dict(source_type="simulated", source_id="truth", building_id="1", carrier="natural_gas",
           meter_boundary_id="natural_gas_import")
CLOCK = {"convention": "standard", "timezone": "Etc/GMT-1"}
REPRESENTATION = "sum_of_independent_zones"
PARAMETERS = [dict(name="infiltration_ach", low=0.2, high=1.5, start=0.4),
              dict(name="heating_setpoint_C", low=17.0, high=24.0, start=19.5)]
HOLDOUT = ["2023-11", "2023-12"]
ACCEPTANCE = dict(maximum_abs_NMBE_pct=5, maximum_CV_RMSE_pct=15, minimum_holdout_months=2)


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def synthetic_year(path: Path, year: int, seed: int) -> Path:
    """The example EPW with seeded monthly and AR(1) daily temperature anomalies and monthly solar factors."""
    lines = EPW.read_text(encoding="latin-1").splitlines(keepends=True)
    header, data = lines[:8], lines[8:]
    rng = np.random.default_rng(seed)
    month_dt, month_solar = rng.normal(0.0, 1.2, 12), rng.uniform(0.85, 1.15, 12)
    daily = np.zeros(365)
    for day in range(365):
        daily[day] = (0.7 * daily[day - 1] if day else 0.0) + rng.normal(0.0, 1.5 * np.sqrt(1 - 0.49))
    out = []
    for index, line in enumerate(data):
        body = line.rstrip("\r\n")
        fields = body.split(",")
        month = int(fields[1]) - 1
        shift = month_dt[month] + daily[index // 24]
        fields[0] = str(year)
        fields[6] = f"{float(fields[6]) + shift:.1f}"
        fields[7] = f"{float(fields[7]) + shift:.1f}"
        for k in (13, 14, 15):
            fields[k] = f"{float(fields[k]) * month_solar[month]:.0f}"
        out.append(",".join(fields) + line[len(body):])
    path.write_text("".join(header) + "".join(out), encoding="latin-1", newline="")
    return path


def monthly_means(epw: Path, year: int, path: Path) -> Path:
    rows = [line.split(",") for line in epw.read_text(encoding="latin-1").splitlines()[8:]]
    frame = pd.DataFrame(dict(month=[int(r[1]) for r in rows], t=[float(r[6]) for r in rows]))
    means = frame.groupby("month").t.mean()
    pd.DataFrame(dict(period=[f"{year}-{m:02d}" for m in means.index], temperature_C=means.to_numpy())).to_csv(
        path, index=False)
    return path


def truth_rows(setup: dict, years: dict, folder: Path, values=TRUTH, building="1", representation=REPRESENTATION,
               engine="Monthly_SS", model=None):
    frames = []
    for year, epw in years.items():
        run = ex.energy_run(setup, dict(values, weather_epw=str(epw), calendar_year=year), folder / f"truth_{year}",
                            engine, model)
        monthly = pd.read_csv(run / "energy_monthly.csv", dtype={"building_id": str})
        frames.append(monthly[(monthly.building_id == building) & (monthly.representation == representation)])
    return pd.concat(frames).sort_values("period_id").reset_index(drop=True)


def observations(truth: pd.DataFrame, path: Path, series: dict, noise: float = 0.0, seed: int = 0) -> Path:
    """series: {series_id: column}; multiplicative Gaussian noise when noise > 0."""
    rng = np.random.default_rng(seed)
    rows = []
    for sid, column in series.items():
        for item in truth.itertuples():
            start = pd.Timestamp(item.period_id + "-01")
            value = float(getattr(item, column)) * (1.0 + noise * rng.standard_normal()) if noise else \
                float(getattr(item, column))
            rows.append(dict(series_id=sid, interval_start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                             interval_end=(start + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%dT%H:%M:%S"),
                             energy_kWh=repr(value)))
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def bridge_config(folder: Path, measured: Path, periods: list, setup=SETUP, series=None, **changes) -> Path:
    data = dict(schema_version="1.0", calibration_id="bridge_test", method="bridge", setup=str(setup),
                engine="Monthly_SS", diagnostics="core", representation=REPRESENTATION,
                measured=dict(observations=str(measured), clock=CLOCK, series=series or {"1/gas": GAS}),
                periods=periods, parameters=copy.deepcopy(PARAMETERS), objective="bridge_least_squares", budget=12,
                holdout_months=HOLDOUT, tolerance_pct=1.0, acceptance=ACCEPTANCE,
                bridge=dict(meter_efficiency_relative_sd=0.05))
    data.update(changes)
    for key in [k for k, v in data.items() if v is None]:
        data.pop(key)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "calibration.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def read(out: Path, name: str):
    return json.loads((out / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Truth of the parametric example (3 zones, gas, AHU in the services zone) on 2023 and a synthetic 2022."""
    folder = tmp_path_factory.mktemp("bridge_world")
    year2 = synthetic_year(folder / "y2022.epw", 2022, 11)
    setup = load_setup(SETUP)
    truth = truth_rows(setup, {2023: EPW, 2022: year2}, folder)
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"})
    noisy = observations(truth, folder / "gas_noisy.csv", {"1/gas": "imported_natural_gas_kWh"}, noise=0.03, seed=5)
    periods2 = [dict(year=2023, weather=dict(epw=str(EPW))), dict(year=2022, weather=dict(epw=str(year2)))]
    return dict(folder=folder, year2=year2, truth=truth, gas=gas, noisy=noisy, periods2=periods2,
                periods1=[dict(year=2023, weather=dict(epw=str(EPW)))])


@pytest.fixture(scope="module")
def two_years(world):
    before = {p: sha(p) for p in (SETUP, ROOT / "configs" / "example.json", ROOT / "configs" / "energy_example.json",
                                  world["gas"], world["year2"])}
    out = cal.calibrate(bridge_config(world["folder"] / "two", world["gas"], world["periods2"]),
                        world["folder"] / "two" / "out")
    return dict(out=out, before=before)


# --------------------------------------------------------------------------------------------- #
# B1: identity, attribution, verification
# --------------------------------------------------------------------------------------------- #
def test_bridge_paths_equal_the_monthly_ss_run_and_the_meter_is_attributed_exactly(world, tmp_path):
    setup = load_setup(SETUP)
    period = ex.materialise_periods([dict(year=2023, kind="epw", source=EPW)], EPW, tmp_path)[0]
    prepared = ex.Workspace(setup, "1", tmp_path / "prep").prepare(TRUTH, period)
    run = ex.energy_run(setup, dict(TRUTH, weather_epw=str(EPW), calendar_year=2023), tmp_path / "run", "Monthly_SS", None)
    assert ex.identity_check(prepared, run, "1", "Monthly_SS", REPRESENTATION) < 1e-9
    assert prepared.monthly.ahu_heating.sum() > 0  # the services zone has AHU flow
    table = ex.attribution(run, "1", REPRESENTATION, {"g": "imported_natural_gas_kWh", "a": "ahu_heating_kWh",
                                                     "z": "zone_heating_delivered_kWh"},
                           prepared.monthly.set_index("period_id").outdoor_temp_C)
    energy = json.loads((run / "energy_config_resolved.json").read_text())
    services = energy["buildings"]["1"]["services"]

    def factor(service):
        t = energy["technologies"][services[service]]
        return 1.0 / (t["performance"]["coefficients"][0] * t["distribution_efficiency"] * t["emission_efficiency"]
                      * t["regulation_efficiency"])
    gas = table[table.series_id == "g"]
    np.testing.assert_allclose(gas.a_zone_heating, factor("zone_heating"), rtol=1e-9)
    np.testing.assert_allclose(gas.a_ahu_heating, factor("ahu_heating"), rtol=1e-9)
    assert abs(factor("zone_heating") - factor("ahu_heating")) > 0.1  # separate paths matter
    np.testing.assert_allclose(table[table.series_id == "a"].a_ahu_heating, 1.0)
    assert (table[table.series_id == "a"].a_zone_heating == 0).all()
    moved = ex.energy_run(setup, dict(infiltration_ach=0.9, heating_setpoint_C=22.0, weather_epw=str(EPW),
                                      calendar_year=2023), tmp_path / "run2", "Monthly_SS", None)
    report = ex.verify_attribution(table, moved, "1", REPRESENTATION)
    assert max(item["max_relative_deviation"] for item in report.values()) < 1e-9


def test_test_building_1_attribution_has_two_paths_and_the_identity_holds(tmp_path):
    setup = isolated_setup(tmp_path, "1")
    period = ex.materialise_periods([dict(year=2023, kind="epw", source=EPW)], EPW, tmp_path)[0]
    prepared = ex.Workspace(setup, "1", tmp_path / "prep").prepare(TRUTH, period)
    run = ex.energy_run(setup, dict(TRUTH, weather_epw=str(EPW), calendar_year=2023), tmp_path / "run", "Monthly_SS", None)
    assert ex.identity_check(prepared, run, "1", "Monthly_SS", REPRESENTATION) < 1e-9
    table = ex.attribution(run, "1", REPRESENTATION, {"g": "imported_natural_gas_kWh"},
                           prepared.monthly.set_index("period_id").outdoor_temp_C)
    assert table.a_zone_heating.iloc[0] == pytest.approx(1.3511, abs=1e-4)
    assert table.a_ahu_heating.iloc[0] == pytest.approx(1.1916, abs=1e-4)
    summer = prepared.monthly[~prepared.monthly.heating_enabled.astype(bool)]
    assert (summer.zone_heating == 0).all() and summer.ahu_heating.sum() > 0  # AHU reheat outside the season


def test_grid_import_netted_against_pv_is_refused(tmp_path):
    """A non-linear meter is refused by the verification run, naming the series."""
    table = pd.DataFrame(dict(series_id="e", column="grid_import_kWh", period_id=[f"2023-{m:02d}" for m in range(1, 13)],
                              a_zone_heating=0.0, a_ahu_heating=0.0, a_zone_cooling=1.0, a_ahu_cooling=0.0,
                              d_zone_heating=0.0, d_ahu_heating=0.0, a_dhw=0.0, q_dhw=0.0, b=0.0))
    setup = load_setup(SETUP)
    run = ex.energy_run(setup, dict(TRUTH, weather_epw=str(EPW), calendar_year=2023), tmp_path / "run", "Monthly_SS", None)
    with pytest.raises(ValueError, match="not a linear function"):
        ex.verify_attribution(table, run, "1", REPRESENTATION)


def test_shifted_reference_epw_matches_the_measured_monthly_means(tmp_path):
    means = {1: 1.0, 2: 3.5, 7: 26.0}
    report = ex.shifted_reference_epw(EPW, 2022, means, tmp_path / "shifted.epw")
    rows = [line.split(",") for line in (tmp_path / "shifted.epw").read_text(encoding="latin-1").splitlines()[8:]]
    frame = pd.DataFrame(dict(year=[r[0] for r in rows], month=[int(r[1]) for r in rows], t=[float(r[6]) for r in rows]))
    assert set(frame.year) == {"2022"}
    for month, value in means.items():
        assert frame[frame.month == month].t.mean() == pytest.approx(value, abs=1e-3)
    assert report["months"]["2022-03"]["measured"] is False and report["months"]["2022-03"]["shift_K"] == 0.0


# --------------------------------------------------------------------------------------------- #
# B2: recovery, uncertainty, rows, outputs
# --------------------------------------------------------------------------------------------- #
def test_two_epw_years_recover_the_truth_and_the_closed_form_agrees(two_years):
    estimate = read(two_years["out"] / "bridge", "estimate.json")
    assert estimate["estimate"]["infiltration_ach"] == pytest.approx(0.8, abs=1e-3)
    assert estimate["estimate"]["heating_setpoint_C"] == pytest.approx(21.0, abs=0.01)
    closed = estimate["closed_form_check"]
    assert closed["status"] == "ok"
    assert abs(closed["difference"]["infiltration_ach"]) < 1e-3 and abs(closed["difference"]["heating_setpoint_C"]) < 0.01
    assert estimate["stop_reason"] == "converged"


def test_rows_are_explained_partial_and_parameter_free_months_excluded(two_years):
    rows = pd.read_csv(two_years["out"] / "bridge" / "rows.csv")
    assert len(rows) == 24 and set(rows.reason) <= {"used", "holdout", "partial_operation", "independent_of_parameters",
                                                    "not_measured"}
    assert set(rows[rows.reason == "partial_operation"].period) == {"2022-10", "2023-10"}
    assert set(rows[rows.reason == "holdout"].period) == set(HOLDOUT)
    # May: AHU reheat depends on the heating set point (neutral return air); June-September use the cooling set point
    assert set(rows[rows.period.str[5:] == "05"].reason) == {"used"}
    assert set(rows[rows.period.str[5:].isin(["06", "07", "08", "09"])].reason) == {"independent_of_parameters"}


def test_type_b_estimates_refit_the_meter_with_scaled_coefficients(two_years, world):
    """Each Type B estimate is the least-squares solution with the meter coefficients scaled by (1 -/+ s).

    The scaled problem has no exact solution (the gains are not scaled), so the fit is close, not exact.
    """
    estimate = read(two_years["out"] / "bridge", "estimate.json")
    type_b = estimate["type_b_meter_efficiency"]
    assert type_b["relative_sd"] == 0.05
    assert 0.05 < type_b["half_range"]["infiltration_ach"] < 0.25
    for name in estimate["parameters"]:
        assert type_b["half_range"][name] == pytest.approx(
            abs(type_b["low_efficiency_estimate"][name] - type_b["high_efficiency_estimate"][name]) / 2, rel=1e-12)
    # lower generation efficiency (coefficients x 1.05) means less useful heat for the same gas: lower infiltration
    assert type_b["low_efficiency_estimate"]["infiltration_ach"] < estimate["estimate"]["infiltration_ach"]
    attribution = pd.read_csv(two_years["out"] / "bridge" / "attribution.csv", dtype={"period_id": str})
    setup = load_setup(SETUP)
    period = ex.materialise_periods([dict(year=2023, kind="epw", source=EPW)], EPW, world["folder"])[0]
    prepared = ex.Workspace(setup, "1", world["folder"] / "typeb").prepare(type_b["low_efficiency_estimate"], period)
    table = attribution[attribution.year == 2023].drop(columns="year")
    predicted = ex.predict(table, prepared.monthly, {"1/gas": 1.05}).set_index("period_id").predicted_kWh
    truth = world["truth"].set_index("period_id").imported_natural_gas_kWh
    months = ["2023-01", "2023-02", "2023-03"]
    np.testing.assert_allclose(predicted.reindex(months), truth.reindex(months), rtol=0.01)


def test_outputs_frozen_run_holdout_and_sources(two_years):
    out = two_years["out"]
    manifest = read(out, "manifest.json")
    assert manifest["status"] == "complete" and manifest["method"] == "bridge"
    assert manifest["frozen_run_reproduces_best"] is True
    holdout = read(out, "holdout.json")
    assert holdout["outcome"] == "accepted" and holdout["holdout_months_aligned"] == HOLDOUT
    verification = read(out / "bridge", "verification.json")
    assert max(verification["engine_vs_bridge_main_series"].values()) < 1e-6
    for name in ("rows.csv", "iterations.csv", "estimate.json", "lumped.json", "checks.json", "periods.json",
                 "attribution.csv"):
        assert (out / "bridge" / name).is_file()
    assert manifest["forward_runs"] <= manifest["budget"]
    assert all(sha(p) == digest for p, digest in two_years["before"].items())
    assert {str(p) for p in two_years["before"] if p.suffix in (".csv", ".epw")} <= set(manifest["input_hashes"])
    lumped = read(out / "bridge", "lumped.json")
    assert lumped["2023"]["H_heating_full_W_K"] > 0 and lumped["2023"]["annual_ahu_heating_kWh"] > 0


def test_one_year_recovers_the_truth(world):
    out = cal.calibrate(bridge_config(world["folder"] / "one", world["gas"], world["periods1"], budget=4),
                        world["folder"] / "one" / "out")
    estimate = read(out / "bridge", "estimate.json")["estimate"]
    assert estimate["infiltration_ach"] == pytest.approx(0.8, abs=1e-3)
    assert estimate["heating_setpoint_C"] == pytest.approx(21.0, abs=0.01)


def test_monthly_mean_temperatures_give_a_flagged_close_estimate(world):
    means = monthly_means(world["year2"], 2022, world["folder"] / "means_2022.csv")
    periods = [world["periods2"][0], dict(year=2022, weather=dict(monthly_mean_csv=str(means)))]
    out = cal.calibrate(bridge_config(world["folder"] / "means", world["gas"], periods),
                        world["folder"] / "means" / "out")
    estimate = read(out / "bridge", "estimate.json")["estimate"]
    assert abs(estimate["infiltration_ach"] - 0.8) <= 0.03 and abs(estimate["heating_setpoint_C"] - 21.0) <= 0.15
    assert "weather_approximation" in {w["code"] for w in read(out / "bridge", "checks.json")}
    assert (out / "bridge" / "weather" / "weather_2022_shift.json").is_file()


def test_noisy_meter_truth_inside_the_joint_region(world):
    out = cal.calibrate(bridge_config(world["folder"] / "noisy", world["noisy"], world["periods2"]),
                        world["folder"] / "noisy" / "out")
    estimate = read(out / "bridge", "estimate.json")
    names = estimate["parameters"]
    d = np.array([estimate["estimate"][n] - TRUTH[n] for n in names])
    covariance = np.array(estimate["covariance"])
    assert d @ np.linalg.inv(covariance) @ d <= len(names) * estimate["joint_95"]["f_quantile"]
    assert estimate["correlation"][0][1] < -0.8
    assert estimate["dof"] == estimate["rows"] - 2


def test_partial_months_kept_on_request_and_bound_warning(world):
    out = cal.calibrate(bridge_config(world["folder"] / "keep", world["gas"], world["periods1"], budget=4,
                                      bridge=dict(meter_efficiency_relative_sd=0.0, partial_months="keep"),
                                      parameters=[dict(name="infiltration_ach", low=0.2, high=0.7, start=0.4),
                                                  PARAMETERS[1]]),
                        world["folder"] / "keep" / "out")
    rows = pd.read_csv(out / "bridge" / "rows.csv")
    assert rows[rows.period == "2023-10"].reason.iloc[0] == "used"
    checks = read(out / "bridge", "checks.json")
    assert any(w["code"] == "bound_active" and w["parameter"] == "infiltration_ach" for w in checks)
    assert read(out / "bridge", "estimate.json")["type_b_meter_efficiency"] == {}


# --------------------------------------------------------------------------------------------- #
# Sub-meter: Test building 1 isolated, AHU heat meter
# --------------------------------------------------------------------------------------------- #
def isolated_setup(folder: Path, building: str) -> Path:
    """One building of the five-building example, the documented libraries otherwise (written in tmp)."""
    project = json.loads((ROOT / "configs" / "example.json").read_text(encoding="utf-8"))
    for key, value in project["inputs"].items():
        if isinstance(value, str) and value.startswith(".."):
            project["inputs"][key] = str((ROOT / "configs" / value).resolve())
    geometry = json.loads(Path(project["inputs"]["geometry"]).read_text(encoding="utf-8"))
    geometry["features"] = [f for f in geometry["features"] if str(f["properties"]["id"]) == building]
    (folder / "geometry.geojson").write_text(json.dumps(geometry), encoding="utf-8")
    project["inputs"]["geometry"] = str(folder / "geometry.geojson")
    (folder / "project.json").write_text(json.dumps(project), encoding="utf-8")
    setup = dict(schema_version="1.0", description="one building of the five-building example",
                 project_config=str(folder / "project.json"), energy_config=str(ROOT / "configs" / "energy_example.json"))
    (folder / "setup.json").write_text(json.dumps(setup), encoding="utf-8")
    return folder / "setup.json"


@pytest.fixture(scope="module")
def building_1(tmp_path_factory):
    folder = tmp_path_factory.mktemp("bridge_tb1")
    setup_path = isolated_setup(folder, "1")
    year2 = synthetic_year(folder / "y2022.epw", 2022, 12)
    truth = truth_rows(load_setup(setup_path), {2023: EPW, 2022: year2}, folder)
    periods = [dict(year=2023, weather=dict(epw=str(EPW))), dict(year=2022, weather=dict(epw=str(year2)))]
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"}, noise=0.03, seed=21)
    ahu = observations(truth, folder / "ahu.csv", {"1/ahu_heat": "ahu_heating_kWh"}, noise=0.03, seed=22)
    runs = {}
    for label, submeters in (("main", None), ("sub", dict(observations=str(ahu), series={
            "1/ahu_heat": dict(building_id="1", simulated_column="ahu_heating_kWh", description="AHU heat meter")}))):
        bridge = dict(meter_efficiency_relative_sd=0.0)
        if submeters:
            bridge["submeters"] = submeters
        config = bridge_config(folder / label, gas, periods, setup=setup_path, bridge=bridge)
        runs[label] = cal.calibrate(config, folder / label / "out")
    return runs


def test_ahu_sub_meter_adds_equations_and_tightens_the_estimate(building_1):
    main = read(building_1["main"] / "bridge", "estimate.json")
    sub = read(building_1["sub"] / "bridge", "estimate.json")
    for estimate in (main, sub):
        assert abs(estimate["estimate"]["infiltration_ach"] - 0.8) < 4 * estimate["standard_error"]["infiltration_ach"]
        assert abs(estimate["estimate"]["heating_setpoint_C"] - 21.0) < 4 * estimate["standard_error"]["heating_setpoint_C"]
    assert sub["standard_error"]["heating_setpoint_C"] < main["standard_error"]["heating_setpoint_C"]
    rows = pd.read_csv(building_1["sub"] / "bridge" / "rows.csv")
    assert set(rows.series_id) == {"1/gas", "1/ahu_heat"}
    assert (rows[(rows.series_id == "1/ahu_heat")].reason == "used").sum() >= 10
    attribution = pd.read_csv(building_1["sub"] / "bridge" / "attribution.csv")
    assert (attribution[attribution.series_id == "1/ahu_heat"].a_ahu_heating == 1.0).all()
    assert read(building_1["sub"] / "bridge", "estimate.json")["closed_form_check"]["status"] == "not_applicable"


def test_opaque_u_scale_and_set_point_are_recovered(world):
    """The H group through the envelope instead of infiltration (WP-C2 override)."""
    folder = world["folder"] / "u_scale"
    folder.mkdir()
    truth = truth_rows(load_setup(SETUP), {2023: EPW}, folder, values={"opaque_u_scale": 1.2, "heating_setpoint_C": 21.0})
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"})
    parameters = [dict(name="opaque_u_scale", low=0.5, high=2.0, start=0.9),
                  dict(name="heating_setpoint_C", low=17.0, high=24.0, start=19.5)]
    out = cal.calibrate(bridge_config(folder, gas, world["periods1"], budget=4, parameters=parameters,
                                      bridge=dict(meter_efficiency_relative_sd=0.0)), folder / "out")
    estimate = read(out / "bridge", "estimate.json")["estimate"]
    assert estimate["opaque_u_scale"] == pytest.approx(1.2, abs=1e-3)
    assert estimate["heating_setpoint_C"] == pytest.approx(21.0, abs=0.01)


def test_ahu_flow_is_recovered_with_infiltration_and_set_point(tmp_path_factory):
    """The ventilation group on Test building 1 (AHU addendum C2): AHU flow x 1.3 against the library value.

    Most information on the flow comes from months without zone heating (AHU reheat), which is reported.
    """
    folder = tmp_path_factory.mktemp("bridge_ahu_flow")
    setup_path = isolated_setup(folder, "1")
    year2 = synthetic_year(folder / "y2022.epw", 2022, 12)
    values = dict(TRUTH, ventilation_flow_scale=1.3)
    truth = truth_rows(load_setup(setup_path), {2023: EPW, 2022: year2}, folder, values=values)
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"})
    periods = [dict(year=2023, weather=dict(epw=str(EPW))), dict(year=2022, weather=dict(epw=str(year2)))]
    parameters = copy.deepcopy(PARAMETERS) + [dict(name="ventilation_flow_scale", low=0.5, high=2.5, start=1.0)]
    out = cal.calibrate(bridge_config(folder, gas, periods, setup=setup_path, parameters=parameters,
                                      bridge=dict(meter_efficiency_relative_sd=0.0, max_iterations=12)),
                        folder / "out")
    estimate = read(out / "bridge", "estimate.json")
    assert estimate["estimate"]["ventilation_flow_scale"] == pytest.approx(1.3, abs=0.005)
    assert estimate["estimate"]["infiltration_ach"] == pytest.approx(0.8, abs=1e-3)
    assert estimate["estimate"]["heating_setpoint_C"] == pytest.approx(21.0, abs=0.01)
    assert estimate["information_share_no_zone_heating"]["ventilation_flow_scale"] > 0.5
    warnings = read(out / "bridge", "checks.json")
    assert any(w["code"] == "information_outside_heating" and w["parameter"] == "ventilation_flow_scale"
               for w in warnings)
    rows = pd.read_csv(out / "bridge" / "rows.csv")
    assert set(rows[rows.period.str[5:].isin(["06", "07", "08", "09"])].reason) == {"used"}  # reheat moves with flow


# --------------------------------------------------------------------------------------------- #
# B3: priors, allocation, base and meter terms
# --------------------------------------------------------------------------------------------- #
def _one_year(world, label, values, parameters, noise=0.0, **bridge):
    folder = world["folder"] / label
    folder.mkdir()
    truth = truth_rows(load_setup(SETUP), {2023: EPW}, folder, values=values)
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"}, noise=noise, seed=41)
    settings = dict(meter_efficiency_relative_sd=0.0, max_iterations=12)
    settings.update(bridge)
    out = cal.calibrate(bridge_config(folder, gas, world["periods1"], budget=4, parameters=parameters,
                                      bridge=settings), folder / "out")
    return out, folder


def test_weak_priors_reproduce_the_data_only_estimate(world):
    parameters = [dict(PARAMETERS[0], prior=dict(mean=0.4, sd=13.0)), dict(PARAMETERS[1], prior=dict(mean=19.5, sd=65.0))]
    folder = world["folder"] / "weak_priors"
    out = cal.calibrate(bridge_config(folder, world["noisy"], world["periods2"], parameters=parameters,
                                      bridge=dict(meter_efficiency_relative_sd=0.0)), folder / "out")
    estimate = read(out / "bridge", "estimate.json")
    data_only = read(out / "bridge", "estimate_data_only.json")
    for name in ("infiltration_ach", "heating_setpoint_C"):
        assert abs(estimate["estimate"][name] - data_only["estimate"][name]) < 0.1 * data_only["standard_error"][name]
    posterior = estimate["priors"]["posterior"]
    assert all(entry["data_informed"] and entry["shrinkage"] > 0.99 for entry in posterior.values())


def test_map_equals_the_linear_gaussian_closed_form():
    rng = np.random.default_rng(3)
    X = np.column_stack([np.ones(14), np.linspace(-1, 1, 14), rng.uniform(-1, 1, 14)])
    y = X @ np.array([2.0, -1.0, 0.5]) + 0.3 * rng.standard_normal(14)
    w = np.full(14, 1 / 0.3 ** 2)
    mean, sd = np.array([1.5, np.nan, 0.0]), np.array([0.2, np.nan, 0.1])
    problem = est.Problem(names=["a", "b", "c"], low=np.full(3, -10.0), high=np.full(3, 10.0), observed=y,
                          series=np.array(["s"] * 14), predict=lambda t: X @ t, weighting="fixed", fixed_weights=w,
                          prior_mean=mean, prior_sd=sd)
    solution = est.solve(problem, np.zeros(3), max_iterations=20, tolerance=1e-12)
    result = est.uncertainty(problem, solution["theta"], solution["predicted"])
    P = np.diag(np.where(np.isfinite(sd), 1 / np.where(np.isfinite(sd), sd, 1) ** 2, 0.0))
    A = X.T @ (X * w[:, None]) + P
    closed = np.linalg.solve(A, X.T @ (w * y) + P @ np.nan_to_num(mean))
    np.testing.assert_allclose(solution["theta"], closed, atol=1e-8)
    np.testing.assert_allclose(result["covariance"], np.linalg.inv(A), atol=1e-8)


def test_two_h_group_parameters_are_allocated_by_their_priors(world):
    """Both prior means below the truth (0.8 ach, U x 1.0): the data raise H and the priors split the rise.

    With a 3 % meter the data fix H but hardly the split, so the MAP follows the linear-Gaussian closed form.
    The set point is not calibrated here: a free parameter correlated with one of the two would couple the
    split (the closed form is then only approximate, as the report says). With a noise-free meter the data
    alone separate the two through the opaque solar and long-wave terms.
    """
    truth = {"infiltration_ach": 0.8}
    parameters = [dict(name="infiltration_ach", low=0.2, high=1.5, start=0.6, prior=dict(mean=0.6, sd=0.2)),
                  dict(name="opaque_u_scale", low=0.5, high=2.0, start=0.8, prior=dict(mean=0.8, sd=0.2))]
    out, folder = _one_year(world, "allocation", truth, parameters, noise=0.03)
    estimate = read(out / "bridge", "estimate.json")
    allocation = estimate["priors"]["allocation"]["H"]
    # the data also carry a little information on the split itself (shrinkage differs), so the MAP split
    # is near, not equal to, the closed form; the exact identity is tested on a collinear model below
    assert sum(allocation["map_share"].values()) == pytest.approx(1.0)
    for name in ("infiltration_ach", "opaque_u_scale"):
        assert allocation["map_share"][name] == pytest.approx(allocation["closed_form_share"][name], abs=0.1)
    posterior = estimate["priors"]["posterior"]
    assert max(posterior[n]["shrinkage"] for n in ("infiltration_ach", "opaque_u_scale")) < 0.5
    truth_h = ex.lumped(ex.Workspace(load_setup(SETUP), "1", folder / "truth_prep").prepare(
        truth, ex.materialise_periods([dict(year=2023, kind="epw", source=EPW)], EPW, folder)[0]))["H_heating_full_W_K"]
    # H is what the data fix: within the statistical spread of a 3 % meter over seven heating months
    assert read(out / "bridge", "lumped.json")["2023"]["H_heating_full_W_K"] == pytest.approx(truth_h, rel=0.03)
    posterior = estimate["priors"]["posterior"]
    assert posterior["infiltration_ach"]["shrinkage"] < 0.5 and posterior["opaque_u_scale"]["shrinkage"] < 0.5
    data_only = read(out / "bridge", "estimate_data_only.json")
    assert data_only["parameters"] == ["infiltration_ach"]
    assert data_only["fixed_at_start"] == {"opaque_u_scale": 0.8}


def test_allocation_closed_form_is_exact_for_a_collinear_group():
    """y depends on p1, p2 only through q = c1 p1 + c2 p2: the MAP split equals the closed form."""
    from dt_prototype.calibration_bridge import priors as pr
    c = np.array([1810.0, 1410.0])
    x = np.linspace(0, 1, 12)
    truth_q = c @ np.array([0.8, 1.0])
    y = truth_q * (1 + x)
    parameters = [dict(name="infiltration_ach", low=0.0, high=3.0, start=0.6, prior=dict(mean=0.6, sd=0.2)),
                  dict(name="opaque_u_scale", low=0.1, high=3.0, start=0.8, prior=dict(mean=0.8, sd=0.2))]
    mean, sd = pr.arrays(parameters)
    problem = est.Problem(names=["infiltration_ach", "opaque_u_scale"], low=np.array([0.0, 0.1]),
                          high=np.array([3.0, 3.0]), observed=y, series=np.array(["s"] * 12),
                          predict=lambda t: (c @ t) * (1 + x), weighting="fixed", fixed_weights=np.full(12, 1e2),
                          prior_mean=mean, prior_sd=sd)
    theta = est.solve(problem, np.array([0.6, 0.8]), max_iterations=30, tolerance=1e-12)["theta"]
    report = pr.allocation(parameters, {"infiltration_ach": "H", "opaque_u_scale": "H"}, theta,
                           lambda name, quantity: c[["infiltration_ach", "opaque_u_scale"].index(name)])["H"]
    for name in ("infiltration_ach", "opaque_u_scale"):
        assert report["map_share"][name] == pytest.approx(report["closed_form_share"][name], abs=1e-6)
    assert report["change_of_quantity_from_prior"] == pytest.approx(truth_q - c @ np.array([0.6, 0.8]), rel=1e-6)


def test_electric_gains_scale_as_the_balance_parameter(world):
    parameters = [dict(PARAMETERS[0]), dict(name="electric_gains_scale", low=0.5, high=2.5, start=1.0)]
    out, _ = _one_year(world, "gains", {"infiltration_ach": 0.8, "electric_gains_scale": 1.3}, parameters)
    estimate = read(out / "bridge", "estimate.json")["estimate"]
    assert estimate["electric_gains_scale"] == pytest.approx(1.3, abs=0.01)
    assert estimate["infiltration_ach"] == pytest.approx(0.8, abs=0.01)


def test_dhw_scale_is_recovered_from_the_gas_meter(world):
    parameters = copy.deepcopy(PARAMETERS) + [dict(name="dhw_scale", low=0.3, high=3.0, start=1.0)]
    out, _ = _one_year(world, "dhw", dict(TRUTH, dhw_scale=1.4), parameters)
    estimate = read(out / "bridge", "estimate.json")["estimate"]
    assert estimate["dhw_scale"] == pytest.approx(1.4, rel=0.01)
    assert estimate["infiltration_ach"] == pytest.approx(0.8, abs=1e-3)
    rows = pd.read_csv(out / "bridge" / "rows.csv")
    assert set(rows[rows.period.isin(["2023-07", "2023-08"])].reason) == {"used"}  # summer: DHW carries the base
    attribution = pd.read_csv(out / "bridge" / "attribution.csv")
    assert (attribution.a_dhw > 0).all()


def test_generation_scale_with_priors_replaces_type_b_and_is_correlated_with_h(world):
    parameters = [dict(PARAMETERS[0], start=0.8, prior=dict(mean=0.8, sd=0.3)), PARAMETERS[1],
                  dict(name="heating_generation_scale", low=0.5, high=1.5, start=1.0, prior=dict(mean=1.0, sd=0.3))]
    out, _ = _one_year(world, "generation", TRUTH, parameters, meter_efficiency_relative_sd=0.05)
    estimate = read(out / "bridge", "estimate.json")
    assert estimate["type_b_meter_efficiency"]["status"] == "replaced"
    names = estimate["parameters"]
    correlation = estimate["correlation"][names.index("infiltration_ach")][names.index("heating_generation_scale")]
    assert abs(correlation) > 0.9
    assert estimate["estimate"]["heating_generation_scale"] == pytest.approx(1.0, abs=0.05)


# --------------------------------------------------------------------------------------------- #
# B4: indirect inference for dynamic engines; B5: coefficient bridge
# --------------------------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def dynamic_truth(tmp_path_factory):
    """Dynamic_RC 5R1C at (0.8 ach, 21 C) on the example year: a model different from the bridge algebra."""
    folder = tmp_path_factory.mktemp("bridge_dynamic")
    truth = truth_rows(load_setup(SETUP), {2023: EPW}, folder, engine="Dynamic_RC", model="5R1C")
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"})
    return dict(folder=folder, gas=gas, periods=[dict(year=2023, weather=dict(epw=str(EPW)))])


def test_indirect_inference_recovers_a_dynamic_truth(dynamic_truth):
    folder = dynamic_truth["folder"] / "b4"
    out = cal.calibrate(bridge_config(folder, dynamic_truth["gas"], dynamic_truth["periods"], engine="Dynamic_RC",
                                      model="5R1C", budget=20, bridge=dict(meter_efficiency_relative_sd=0.0)),
                        folder / "out")
    consistency = read(out / "bridge", "consistency.json")
    auxiliary, structural = consistency["auxiliary_estimate"], consistency["structural_estimate"]
    # the bridge alone (auxiliary model) is biased against a 5R1C truth; the consistency step removes it
    assert abs(auxiliary["infiltration_ach"] - 0.8) > 0.02 or abs(auxiliary["heating_setpoint_C"] - 21.0) > 0.1
    assert structural["infiltration_ach"] == pytest.approx(0.8, abs=0.02)
    assert structural["heating_setpoint_C"] == pytest.approx(21.0, abs=0.10)
    assert consistency["stop_reason"] == "converged" and consistency["binding_status"] == "computed"
    assert read(out / "bridge", "estimate.json")["estimate"] == pytest.approx(structural)
    manifest = read(out, "manifest.json")
    assert manifest["forward_runs"] <= 20 and manifest["frozen_run_reproduces_best"] is True
    assert (out / "bridge" / "model_form.csv").is_file()


def test_consistency_step_is_the_identity_for_monthly_ss(world):
    folder = world["folder"] / "b4_identity"
    out = cal.calibrate(bridge_config(folder, world["gas"], world["periods1"], budget=12,
                                      bridge=dict(meter_efficiency_relative_sd=0.0, consistency="on")), folder / "out")
    consistency = read(out / "bridge", "consistency.json")
    assert consistency["change_relative_to_bounds"] < 1e-6
    assert consistency["stop_reason"] == "converged" and len(consistency["iterations"]) == 1
    binding = np.array(consistency["binding_matrix"])
    np.testing.assert_allclose(binding, np.eye(2), atol=1e-4)
    auto = cal.calibrate(bridge_config(world["folder"] / "b4_auto", world["gas"], world["periods1"], budget=4,
                                       bridge=dict(meter_efficiency_relative_sd=0.0)), world["folder"] / "b4_auto" / "out")
    assert not (auto / "bridge" / "consistency.json").exists()


def test_monthly_engine_against_a_dynamic_truth_flags_the_model_form(dynamic_truth):
    folder = dynamic_truth["folder"] / "model_form"
    out = cal.calibrate(bridge_config(folder, dynamic_truth["gas"], dynamic_truth["periods"], budget=4,
                                      bridge=dict(meter_efficiency_relative_sd=0.0, consistency="off")), folder / "out")
    estimate = read(out / "bridge", "estimate.json")["estimate"]
    assert abs(estimate["infiltration_ach"] - 0.8) > 0.02 or abs(estimate["heating_setpoint_C"] - 21.0) > 0.1
    codes = {w["code"] for w in read(out / "bridge", "checks.json")}
    assert codes & {"excluded_month_residual", "large_residual", "engine_large_residual", "residual_autocorrelation"}
    rows = pd.read_csv(out / "bridge" / "rows.csv")
    assert rows[rows.period == "2023-10"].reason.iloc[0] == "partial_operation"


def _inverse_artifact(folder: Path, gas: Path, year: int = 2023, step: float = 0.1) -> Path:
    """A dt-inverse-models 5p_monthly fit of the meter (0.1 C change-point grid), weather from the example EPW."""
    from dt_prototype.Inverse_models.workflow import run_inverse
    rows = [line.split(",") for line in EPW.read_text(encoding="latin-1").splitlines()[8:]]
    times = pd.date_range(f"{year}-01-01 00:00", periods=8760, freq="h")
    pd.DataFrame(dict(time=times.strftime("%Y-%m-%d %H:%M:%S"), temperature_C=[float(r[6]) for r in rows],
                      ghi_Wm2=[float(r[13]) for r in rows], weather_id="default")).to_csv(folder / "weather.csv", index=False)
    observed = pd.read_csv(gas)
    observed = observed[observed.interval_start.str[:4] == str(year)].copy()
    observed["split"] = np.where(observed.interval_start.str[:7].isin(HOLDOUT), "validation", "train")
    observed.to_csv(folder / "gas_inverse.csv", index=False)
    config = dict(schema_version="1.0", operation="fit", clock=CLOCK,
                  source=dict(type="csv", observations=str(folder / "gas_inverse.csv"), weather=str(folder / "weather.csv"),
                              series={"1/gas": dict(GAS, weather_id="default", scenario_id="baseline")}),
                  models=[dict(backend="5p_monthly", options=dict(fit=dict(change_point_step_C=step)))])
    (folder / "inverse.json").write_text(json.dumps(config), encoding="utf-8")
    run_inverse(folder / "inverse.json", folder / "inverse")
    return folder / "inverse"


@pytest.mark.parametrize("step", [0.1, 0.5])
def test_coefficient_bridge_recovers_the_truth_from_a_5p_artifact(world, step):
    """The change points are held at the artifact's values on both sides: consistent even on a coarse grid."""
    folder = world["folder"] / f"b5_{step}"
    folder.mkdir()
    artifact = _inverse_artifact(folder, world["gas"], step=step)
    out = cal.calibrate(bridge_config(folder, world["gas"], world["periods1"], budget=4,
                                      bridge=dict(meter_efficiency_relative_sd=0.0, target="inverse_artifact",
                                                  inverse_artifact=str(artifact))), folder / "out")
    estimate = read(out / "bridge", "estimate.json")
    assert estimate["method"] == "coefficient_bridge"
    assert estimate["estimate"]["infiltration_ach"] == pytest.approx(0.8, abs=0.01)
    assert estimate["estimate"]["heating_setpoint_C"] == pytest.approx(21.0, abs=0.05)
    assert estimate["analytic_start"]["status"] == "ok"
    assert estimate["uncertainty"].startswith("not available")
    assert read(out, "holdout.json")["outcome"] == "accepted"
    codes = {w["code"] for w in read(out / "bridge", "checks.json")}
    assert ("coarse_change_point" in codes) == (step > 0.1)


def test_coefficient_bridge_refuses_opendsm_artifacts(tmp_path):
    from dt_prototype.calibration_bridge import coefficients as co
    (tmp_path / "model_index.json").write_text(json.dumps(dict(schema_version="1.0", models=[
        dict(series_id="1/gas", model_id="opendsm_billing", artifact="models/x/artifact.json", sha256="0")])),
        encoding="utf-8")
    with pytest.raises(ValueError, match="only 5p_monthly"):
        co.load_artifact(tmp_path, "1/gas")


def test_electricity_meter_adds_cooling_equations(world):
    """A second carrier: the gross electricity meter carries the cooling paths, which depend on infiltration."""
    electricity = observations(world["truth"], world["folder"] / "el.csv",
                               {"1/el": "gross_electricity_kWh"}, noise=0.03, seed=31)
    submeters = dict(observations=str(electricity), series={"1/el": dict(building_id="1",
                                                                         simulated_column="gross_electricity_kWh")})
    runs = {}
    for label, bridge in (("gas_only", dict(meter_efficiency_relative_sd=0.0)),
                          ("gas_el", dict(meter_efficiency_relative_sd=0.0, submeters=submeters))):
        runs[label] = cal.calibrate(bridge_config(world["folder"] / label, world["noisy"], world["periods2"],
                                                  bridge=bridge), world["folder"] / label / "out")
    gas_only = read(runs["gas_only"] / "bridge", "estimate.json")
    both = read(runs["gas_el"] / "bridge", "estimate.json")
    rows = pd.read_csv(runs["gas_el"] / "bridge" / "rows.csv")
    used = rows[(rows.series_id == "1/el") & (rows.reason == "used")]
    assert len(used) >= 6 and set(used.period.str[5:]) >= {"06", "07", "08"}  # cooling months add equations
    assert both["standard_error"]["infiltration_ach"] < gas_only["standard_error"]["infiltration_ach"]
    attribution = pd.read_csv(runs["gas_el"] / "bridge" / "attribution.csv")
    el = attribution[attribution.series_id == "1/el"]
    assert (el.a_zone_cooling > 0).all() and (el.a_zone_heating == 0).all()  # gas heating, electric cooling


# --------------------------------------------------------------------------------------------- #
# Statistics (pure numerics)
# --------------------------------------------------------------------------------------------- #
@pytest.mark.parametrize("q,d1,d2,value", [(0.95, 2, 12, 3.885), (0.95, 3, 20, 3.098), (0.95, 1, 10, 4.965),
                                           (0.95, 2, 26, 3.369)])
def test_f_quantile_against_tables(q, d1, d2, value):
    assert f_quantile(q, d1, d2) == pytest.approx(value, abs=0.002)


def _linear_problem(rng, noise=1.0):
    x = np.linspace(-1, 1, 14)
    X = np.column_stack([np.ones_like(x), x])
    truth = np.array([2.0, -1.0])
    y = X @ truth + noise * rng.standard_normal(len(x))
    return est.Problem(names=["a", "b"], low=np.array([-10.0, -10.0]), high=np.array([10.0, 10.0]), observed=y,
                       series=np.array(["s"] * len(x)), predict=lambda t: X @ t), X, truth


def test_ols_covariance_is_the_analytic_one():
    problem, X, _ = _linear_problem(np.random.default_rng(1))
    solution = est.solve(problem, np.zeros(2))
    result = est.uncertainty(problem, solution["theta"], solution["predicted"])
    residual = problem.observed - X @ solution["theta"]
    analytic = residual @ residual / (len(residual) - 2) * np.linalg.inv(X.T @ X)
    np.testing.assert_allclose(result["covariance"], analytic, rtol=1e-6, atol=1e-12)
    np.testing.assert_allclose(solution["theta"], np.linalg.lstsq(X, problem.observed, rcond=None)[0], atol=1e-6)


def test_joint_region_coverage_on_a_linear_model():
    rng = np.random.default_rng(2026)
    inside = 0
    for _ in range(1000):
        problem, _, truth = _linear_problem(rng)
        solution = est.solve(problem, np.zeros(2), max_iterations=3)
        result = est.uncertainty(problem, solution["theta"], solution["predicted"])
        d = solution["theta"] - truth
        inside += d @ np.linalg.inv(result["covariance"]) @ d <= 2 * result["f_quantile"]
    assert 0.93 <= inside / 1000 <= 0.97


def test_information_share_is_conditional():
    """1 - C_all,ii / C_without,ii: a parameter that the remaining rows cannot identify gets 1."""
    J = np.array([[1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
    share = est.information_share(J, np.ones(3), np.array([False, True, True]))
    np.testing.assert_allclose(share, [1.0 / 3.0, 1.0], atol=1e-9)
    collinear = np.array([[1.0, 1.0], [2.0, 2.0], [1.0, 1.001], [0.0, 1.0]])
    share = est.information_share(collinear, np.ones(4), np.array([False, False, False, True]))
    assert share.min() > 0.9   # the last row breaks the collinearity: nearly all the conditional information


# --------------------------------------------------------------------------------------------- #
# Configuration and groups (no runs)
# --------------------------------------------------------------------------------------------- #
def test_groups_and_unsupported_parameters():
    assert ex.check_parameters([dict(name="dhw_scale"), dict(name="heating_generation_scale")]) == {
        "dhw_scale": "base", "heating_generation_scale": "meter"}
    with_priors = [dict(name="infiltration_ach", prior=dict(mean=0.6, sd=0.2)),
                   dict(name="opaque_u_scale", prior=dict(mean=1.0, sd=0.2))]
    assert ex.check_parameters(with_priors) == {"infiltration_ach": "H", "opaque_u_scale": "H"}
    assert [p["name"] for p in ex.data_only_parameters(with_priors)] == ["infiltration_ach"]
    with pytest.raises(ValueError, match="give each of them a prior"):
        ex.check_parameters([with_priors[0], dict(name="window_u_scale")])
    with pytest.raises(ValueError, match="several balance groups"):
        ex.check_parameters([dict(name="wwr")])
    assert ex.check_parameters([dict(name="infiltration_ach"), dict(name="heating_setpoint_C"),
                                dict(name="ventilation_flow_scale")]) == {
        "infiltration_ach": "H", "heating_setpoint_C": "balance", "ventilation_flow_scale": "ventilation"}
    for pair, group in ((("infiltration_ach", "opaque_u_scale"), "'H' group"),
                        (("heating_setpoint_C", "electric_gains_scale"), "'balance' group"),
                        (("ventilation_flow_scale", "ahu_heat_recovery_eff"), "'ventilation' group")):
        with pytest.raises(ValueError, match=group):
            ex.check_parameters([dict(name=n) for n in pair])


@pytest.mark.parametrize("changes,message", [
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, colour="red")), "unknown fields"),
    (dict(bridge=dict()), "meter_efficiency_relative_sd is required"),
    (dict(objective="cvrmse_monthly"), "uses objective"),
    (dict(holdout_months=["2021-01"]), "outside the periods"),
    (dict(seed=3), "seed applies"),
    (dict(parameters=[dict(PARAMETERS[0], feature="heating_slope"), PARAMETERS[1]]), "feature applies"),
    (dict(parameters=[dict(PARAMETERS[0], prior=dict(mean=2.0, sd=0.2)), PARAMETERS[1]]), "outside the bounds"),
    (dict(parameters=[dict(PARAMETERS[0], prior=dict(mean=0.6, sd=0.0)), PARAMETERS[1]]), "sd must be above 0"),
    (dict(parameters=[dict(PARAMETERS[0], prior=dict(mean=0.6, sd=0.2, source="x")), PARAMETERS[1]]),
     r"prior needs exactly"),
    (dict(parameters=[dict(PARAMETERS[0], prior=dict(mean=True, sd=0.2)), PARAMETERS[1]]), "finite number"),
    (dict(budget=3), "budget 3 is below"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, weighting="wls_relative")), "relative_meter_sd"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, consistency="sometimes")), "consistency must be one of"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, consistency_iterations=0)), "consistency_iterations"),
    (dict(engine="Dynamic_RC", model="5R1C", budget=4), "budget 4 is below"),   # the consistency step needs runs
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, target="inverse_artifact")), "inverse_artifact must be"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, inverse_artifact=".")), "applies to target inverse_artifact"),
    (dict(periods=[dict(year=2024, weather=dict(epw=str(EPW)))]), "non-leap"),
    (dict(periods=[dict(year=2023, weather=dict(epw=str(EPW))), dict(year=2023, weather=dict(epw=str(EPW)))]),
     "duplicate year"),
    (dict(parameters=[dict(name="cooling_setpoint_C", low=24, high=28, start=26)]), "several balance groups"),
    # B6: the reference-year sensitivity of a dynamic engine costs one run per parameter
    (dict(engine="Dynamic_RC", model="5R1C", budget=5, bridge=dict(meter_efficiency_relative_sd=0.05, consistency="off")),
     "budget 5 is below"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, reference_check="missing.csv")), "predictions file not found"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, reference_check=dict(predictions="x.csv", colour=1))),
     "reference_check must be"),
    (dict(bridge=dict(meter_efficiency_relative_sd=0.05, covariance="sandwich")), "covariance must be one of"),
])
def test_bridge_configuration_is_strict(world, tmp_path, changes, message):
    changes = dict(changes)
    periods = changes.pop("periods", world["periods1"])
    with pytest.raises(ValueError, match=message):
        cal.load_config(bridge_config(tmp_path, world["gas"], periods, **changes))


def test_bridge_calibration_is_registered():
    from dt_prototype.common.solvers import get_method
    method = get_method("bridge_calibration")
    assert (method.role, method.status, method.resolution) == ("hybrid", "implemented", "monthly")
    assert "bridge" in cal.METHODS and cal.METHOD_OBJECTIVE["bridge"] == "bridge_least_squares"


def test_bridge_fields_are_refused_for_other_methods(world, tmp_path):
    path = bridge_config(tmp_path, world["gas"], world["periods1"], method="signature", objective="cvrmse_monthly",
                         parameters=[dict(PARAMETERS[0], feature="heating_slope")], budget=4)
    with pytest.raises(ValueError, match="apply to the bridge method only"):
        cal.load_config(path)


def test_sub_meter_configuration(world, tmp_path):
    good = dict(observations=str(world["gas"]), series={"s": dict(building_id="1", simulated_column="ahu_heating_kWh")})
    cal.load_config(bridge_config(tmp_path, world["gas"], world["periods1"],
                                  bridge=dict(meter_efficiency_relative_sd=0.0, submeters=good)))
    for series, message in (({"1/gas": dict(building_id="1", simulated_column="ahu_heating_kWh")}, "main series"),
                            ({"s": dict(building_id="9", simulated_column="ahu_heating_kWh")}, "metered building"),
                            ({"s": dict(building_id="1", simulated_column="fans_kWh")}, "cannot be attributed")):
        bad = dict(observations=str(world["gas"]), series=series)
        with pytest.raises(ValueError, match=message):
            cal.load_config(bridge_config(tmp_path, world["gas"], world["periods1"],
                                          bridge=dict(meter_efficiency_relative_sd=0.0, submeters=bad)))


# --------------------------------------------------------------------------------------------- #
# B6: reference-year result, band and cross-check; B7: calibration card; recipe paths
# --------------------------------------------------------------------------------------------- #
def _reference_truth(world) -> pd.DataFrame:
    """The truth on the reference year (the setup's own weather: the example EPW, 2023)."""
    truth = world["truth"]
    return truth[truth.period_id.str[:4] == "2023"].reset_index(drop=True)


def _truth_predictions(world, path: Path, factor: float = 1.0) -> Path:
    """A predictions file in the dt-inverse-models layout carrying the truth's reference-year meter energy."""
    truth = _reference_truth(world)
    pd.DataFrame(dict(series_id="1/gas", model_id="truth", period_id=truth.period_id,
                      predicted_energy_kWh=truth.imported_natural_gas_kWh * factor)).to_csv(path, index=False)
    return path


def test_reference_band_contains_the_truth_and_equals_the_frozen_run(two_years, world):
    out = two_years["out"]
    reference = read(out / "bridge", "reference_annual.json")
    gas = reference["annual"]["1/gas"]
    truth = float(_reference_truth(world).imported_natural_gas_kWh.sum())
    assert gas["value_kWh"] == pytest.approx(truth, rel=1e-4)
    assert gas["combined_95_kWh"][0] <= truth <= gas["combined_95_kWh"][1]
    # the result at the estimate is the frozen run (the engine on the reference year)
    frozen = Path(read(out, "manifest.json")["frozen_run"])
    assert gas["value_kWh"] == pytest.approx(
        float(ex.run_rows(frozen, "1", "Monthly_SS", REPRESENTATION).imported_natural_gas_kWh.sum()), rel=1e-9)
    # a noise-free meter: the statistical band is not zero-width while the residual variance is above zero
    estimate = read(out / "bridge", "estimate.json")
    assert (estimate["residual_variance_kWh2"] > 0) == (gas["statistical_sd_kWh"] > 0)
    assert gas["statistical_sd_kWh"] < 1e-3 * gas["meter_efficiency_u_kWh"]
    monthly = pd.read_csv(out / "bridge" / "reference_monthly.csv", dtype={"period_id": str})
    assert monthly[monthly.quantity == "1/gas"].value_kWh.sum() == pytest.approx(gas["value_kWh"], rel=1e-12)
    assert reference["method"]["sensitivity"].startswith("bridge algebra") and reference["engine_runs"] == 0


def test_reference_prediction_band_coverage_on_a_linear_model():
    """95 % band of a linear functional of the estimate (J Cov J', t quantile): coverage 0.93-0.97."""
    from dt_prototype.calibration_bridge.reference import statistical_sd
    rng = np.random.default_rng(1919)
    x_reference = np.array([1.0, 0.6])        # the reference-year functional of the parameters
    covered = 0
    for _ in range(1000):
        problem, _, truth = _linear_problem(rng)
        solution = est.solve(problem, np.zeros(2), max_iterations=3)
        result = est.uncertainty(problem, solution["theta"], solution["predicted"])
        sd = float(statistical_sd(x_reference, result["covariance"]))
        covered += abs(x_reference @ (solution["theta"] - truth)) <= result["t_quantile"] * sd
    assert 0.93 <= covered / 1000 <= 0.97


def test_meter_efficiency_moves_the_useful_heat_more_than_the_meter_energy(two_years):
    reference = read(two_years["out"] / "bridge", "reference_annual.json")
    meter = reference["annual"]["1/gas"]["meter_efficiency_u_kWh"]
    useful = reference["annual"]["useful_heating_kWh"]["meter_efficiency_u_kWh"]
    assert meter > 0 and useful > 0
    assert reference["meter_efficiency_ratio_useful_to_meter"] == pytest.approx(useful / meter)
    assert useful >= 5 * meter
    assert reference["method"]["meter_efficiency"]["status"] == "computed"
    assert "useful heat" in reference["meter_efficiency_note"]
    assert reference["lumped"]["H_heating_full_W_K"]["meter_efficiency_u"] > 0


def test_cross_check_with_the_inverse_normalisation(world):
    folder = world["folder"] / "cross"
    folder.mkdir()
    runs = {}
    for label, factor in (("same", 1.0), ("scaled", 1.2)):
        predictions = _truth_predictions(world, folder / f"predictions_{label}.csv", factor)
        runs[label] = cal.calibrate(bridge_config(folder / label, world["gas"], world["periods1"], budget=4,
                                                  bridge=dict(meter_efficiency_relative_sd=0.05,
                                                              reference_check=str(predictions))),
                                    folder / label / "out")
    same, scaled = (read(runs[k] / "bridge", "reference_check.json") for k in ("same", "scaled"))
    assert same["status"] == "consistent" and abs(same["difference_kWh"]) <= same["limit_kWh"]
    assert scaled["status"] == "inconsistent" and scaled["relative_difference"] == pytest.approx(0.2, rel=1e-3)
    for check in (same, scaled):    # no inverse uncertainty: stated, never assumed
        assert check["inverse_sd_kWh"] is None and "none is assumed" in check["inverse_sd_note"]
        assert check["year_matches_reference"] is True
    codes = {w["code"] for w in read(runs["scaled"] / "bridge", "checks.json")}
    assert "reference_check_inconsistent" in codes
    assert "reference_check_inconsistent" not in {w["code"] for w in read(runs["same"] / "bridge", "checks.json")}
    manifest = read(runs["same"], "manifest.json")
    assert str((folder / "predictions_same.csv").resolve()) in manifest["input_hashes"]


def test_cross_check_accepts_an_inverse_artifact_and_a_stated_uncertainty(world, tmp_path):
    from dt_prototype.calibration_bridge import reference as rf
    artifact = _inverse_artifact(tmp_path, world["gas"])
    check = rf.validate_check(str(artifact), tmp_path)            # the folder: its predictions.csv
    assert check["predictions"] == (artifact / "predictions.csv").resolve() and check["annual_sd_kWh"] is None
    annual = rf._inverse_annual(check, "1/gas", 2023)
    truth = float(_reference_truth(world).imported_natural_gas_kWh.sum())
    assert annual["status"] == "ok" and annual["annual_kWh"] == pytest.approx(truth, rel=0.05)
    stated = rf.validate_check(dict(predictions=str(artifact / "predictions.csv"), annual_sd_kWh=1500.0), tmp_path)
    assert stated["annual_sd_kWh"] == 1500.0
    with pytest.raises(ValueError, match="model_id"):
        rf.validate_check(dict(predictions=str(artifact), model_id="nope"), tmp_path)


def test_calibration_card_holds_the_numbers_of_its_source_files(two_years):
    from dt_prototype.calibration_bridge.card import CARD_JSON, CARD_MD
    out = two_years["out"]
    card = read(out, CARD_JSON)
    assert set(card) == {"calibration_id", "method", "variant", "engine", "model", "data", "parameters",
                         "joint_region", "lumped_reference_year", "uncertainty_budget", "reference", "consistency",
                         "checks", "holdout", "frozen_run_reproduces_estimate", "files"}
    estimate = read(out / "bridge", "estimate.json")
    reference = read(out / "bridge", "reference_annual.json")
    for item in card["parameters"]:
        assert item["estimate"] == estimate["estimate"][item["name"]]
        assert item["standard_error"] == estimate["standard_error"][item["name"]]
        assert item["marginal_95"] == estimate["marginal_95"][item["name"]]
    assert card["joint_region"]["half_axes"] == estimate["joint_95"]["half_axes"]
    assert card["reference"]["meter"]["value_kWh"] == reference["annual"]["1/gas"]["value_kWh"]
    assert card["reference"]["meter"]["combined_95_kWh"] == reference["annual"]["1/gas"]["combined_95_kWh"]
    assert card["lumped_reference_year"] == reference["lumped"]
    assert card["holdout"]["outcome"] == read(out, "holdout.json")["outcome"]
    assert card["data"]["rows_by_reason"] == {str(k): int(v) for k, v in pd.read_csv(
        out / "bridge" / "rows.csv").reason.value_counts().items()}
    budget = {line["source"]: line for line in card["uncertainty_budget"]}
    assert set(budget) == {"statistical (parameters)", "meter efficiency (Type B)", "weather approximation",
                           "model form", "partial-operation months"}
    assert budget["meter efficiency (Type B)"]["standard_uncertainty_kWh"] == \
        reference["annual"]["1/gas"]["meter_efficiency_u_kWh"]
    assert not budget["model form"]["included_in_band"]
    assert budget["partial-operation months"]["size"]["excluded_months"] == 2
    assert all((out / path).is_file() for path in card["files"].values())
    text = (out / CARD_MD).read_text(encoding="utf-8")
    assert "## Uncertainty budget (annual meter energy, reference year)" in text
    assert "| Source | Standard uncertainty (kWh) or size | In the band | Note |" in text
    assert "| model form |" in text and "## Reference-year result" in text
    hashes = read(out, "manifest.json")["output_hashes"]
    assert hashes[CARD_JSON] == sha(out / CARD_JSON) and hashes[CARD_MD] == sha(out / CARD_MD)


def test_reference_band_of_a_dynamic_engine_states_the_model_form_limit(dynamic_truth):
    folder = dynamic_truth["folder"] / "b6"
    out = cal.calibrate(bridge_config(folder, dynamic_truth["gas"], dynamic_truth["periods"], engine="Dynamic_RC",
                                      model="5R1C", budget=20, bridge=dict(meter_efficiency_relative_sd=0.05)),
                        folder / "out")
    reference = read(out / "bridge", "reference_annual.json")
    assert reference["engine_runs"] == 2 and "linearised from 2 engine runs" in reference["method"]["sensitivity"]
    assert reference["method"]["meter_efficiency"]["status"] == "computed_structural"
    frozen = Path(read(out, "manifest.json")["frozen_run"])
    gas = float(ex.run_rows(frozen, "1", "Dynamic_RC 5R1C", REPRESENTATION).imported_natural_gas_kWh.sum())
    assert reference["annual"]["1/gas"]["value_kWh"] == pytest.approx(gas, rel=1e-9)
    form = reference["model_form"]
    assert form["included_in_band"] is False and "lower bound" in form["note"] and "Dynamic_RC 5R1C" in form["note"]
    assert abs(form["indicator_kWh"]["1/gas"]) > 0 and set(form["consistency_shift"]) == set(TRUTH)
    card = read(out, "calibration_card.json")
    line = next(x for x in card["uncertainty_budget"] if x["source"] == "model form")
    assert line["size_kWh"] == form["indicator_kWh"]["1/gas"] and "indicator" in line["display"]
    assert "lower bound" in (out / "calibration_card.md").read_text(encoding="utf-8")
    manifest = read(out, "manifest.json")
    assert manifest["forward_runs"] <= 20 and manifest["method_details"]["reference"]["engine_runs"] == 2


def test_coefficient_bridge_has_a_reference_result_without_a_statistical_band(world, tmp_path):
    artifact = _inverse_artifact(tmp_path, world["gas"])
    out = cal.calibrate(bridge_config(tmp_path, world["gas"], world["periods1"], budget=4,
                                      bridge=dict(meter_efficiency_relative_sd=0.0, target="inverse_artifact",
                                                  inverse_artifact=str(artifact), reference_check=str(artifact))),
                        tmp_path / "out")
    reference = read(out / "bridge", "reference_annual.json")
    gas = reference["annual"]["1/gas"]
    assert gas["statistical_sd_kWh"] is None and gas["combined_95_kWh"] is None
    assert gas["value_kWh"] == pytest.approx(float(_reference_truth(world).imported_natural_gas_kWh.sum()), rel=1e-3)
    assert read(out / "bridge", "reference_check.json")["status"] == "not_assessed"
    card = read(out, "calibration_card.json")
    assert card["variant"] == "coefficient_bridge" and card["joint_region"] is None


def test_noisy_two_year_calibration_end_to_end_with_its_card(world):
    folder = world["folder"] / "end_to_end"
    out = cal.calibrate(bridge_config(folder, world["noisy"], world["periods2"]), folder / "out")
    estimate = read(out / "bridge", "estimate.json")
    d = np.array([estimate["estimate"][n] - TRUTH[n] for n in estimate["parameters"]])
    assert d @ np.linalg.inv(np.array(estimate["covariance"])) @ d <= 2 * estimate["joint_95"]["f_quantile"]
    assert read(out, "holdout.json")["outcome"] == "accepted"
    card = read(out, "calibration_card.json")
    assert card["holdout"]["outcome"] == "accepted" and card["frozen_run_reproduces_estimate"] is True
    assert all(item["standard_error"] > 0 for item in card["parameters"])
    gas = card["reference"]["meter"]
    assert gas["statistical_95_kWh"][0] < gas["value_kWh"] < gas["statistical_95_kWh"][1]
    truth = float(_reference_truth(world).imported_natural_gas_kWh.sum())
    assert gas["combined_95_kWh"][0] <= truth <= gas["combined_95_kWh"][1]


def test_recipe_resolves_relative_bridge_paths(world, tmp_path):
    import os
    from dt_prototype.recipe import run_recipe
    sub = tmp_path / "case"
    sub.mkdir()
    predictions = _truth_predictions(world, sub / "inverse_predictions.csv")
    path = bridge_config(sub, world["gas"], world["periods1"], budget=4,
                         bridge=dict(meter_efficiency_relative_sd=0.05, reference_check="inverse_predictions.csv"))
    data = json.loads(path.read_text(encoding="utf-8"))
    data["setup"] = os.path.relpath(SETUP, sub)
    data["measured"]["observations"] = os.path.relpath(world["gas"], sub)
    data["periods"] = [dict(year=2023, weather=dict(epw=os.path.relpath(EPW, sub)))]
    path.write_text(json.dumps(data), encoding="utf-8")
    recipe = dict(schema_version="1.0", recipe_id="bridge",
                  stages=[dict(id="calibrate", type="calibrate", config="case/calibration.json")])
    (tmp_path / "recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    out = run_recipe(tmp_path / "recipe.json", tmp_path / "run")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete", manifest["stages"][0].get("error")
    resolved = json.loads((out / "_recipe" / "calibrate.json").read_text(encoding="utf-8"))
    assert Path(resolved["periods"][0]["weather"]["epw"]) == EPW.resolve()
    assert Path(resolved["bridge"]["reference_check"]) == predictions.resolve()
    assert read(out / "calibrate" / "bridge", "reference_check.json")["status"] == "consistent"
    assert (out / "calibrate" / "calibration_card.md").is_file()


# --------------------------------------------------------------------------------------------- #
# Decisions D1-D5 of the five-building verification (19 November 2026)
# --------------------------------------------------------------------------------------------- #
def test_robust_covariance_is_the_hc3_sandwich():
    problem, X, _ = _linear_problem(np.random.default_rng(3))
    solution = est.solve(problem, np.zeros(2))
    result = est.uncertainty(problem, solution["theta"], solution["predicted"])
    residual = problem.observed - X @ solution["theta"]
    inverse = np.linalg.inv(X.T @ X)
    leverage = np.einsum("ij,jk,ik->i", X, inverse, X)
    meat = (X * (residual / (1 - leverage))[:, None] ** 2).T @ X
    np.testing.assert_allclose(est.robust_covariance(result, residual), inverse @ meat @ inverse, rtol=1e-6)


def test_robust_covariance_covers_under_proportional_noise():
    """D1: meter noise proportional to the consumption (months 1-11 units): the model covariance under-covers."""
    rng = np.random.default_rng(2611)
    x = np.linspace(0, 1, 14)
    X = np.column_stack([np.ones_like(x), 10 * x])
    truth = np.array([1.0, 1.0])
    covered = {"model": 0, "robust": 0}
    for _ in range(1000):
        y = X @ truth * (1 + 0.1 * rng.standard_normal(len(x)))
        problem = est.Problem(names=["a", "b"], low=np.array([-10.0, -10.0]), high=np.array([10.0, 10.0]),
                              observed=y, series=np.array(["s"] * len(x)), predict=lambda t: X @ t)
        solution = est.solve(problem, np.zeros(2), max_iterations=3)
        result = est.uncertainty(problem, solution["theta"], solution["predicted"])
        d = solution["theta"] - truth
        for key, covariance in (("model", result["covariance"]),
                                ("robust", est.robust_covariance(result, y - solution["predicted"]))):
            covered[key] += d @ np.linalg.solve(covariance, d) <= 2 * result["f_quantile"]
    assert 0.93 <= covered["robust"] / 1000 <= 0.98
    assert covered["model"] < covered["robust"]


def test_covariance_choice_auto_rule():
    from dt_prototype.calibration_bridge.run import _choose_covariance
    problem, X, _ = _linear_problem(np.random.default_rng(4))
    solution = est.solve(problem, np.zeros(2))
    result = est.uncertainty(problem, solution["theta"], solution["predicted"])
    assert _choose_covariance("auto", problem, result, solution["predicted"])["method"] == "robust"
    assert _choose_covariance("model", problem, result, solution["predicted"])["method"] == "model"
    problem.weighting, problem.relative_sd = "wls_relative", 0.03
    assert _choose_covariance("auto", problem, result, solution["predicted"])["method"] == "model"
    problem.weighting = "ols"
    problem.prior_mean, problem.prior_sd = np.array([2.0, np.nan]), np.array([0.5, np.nan])
    assert _choose_covariance("auto", problem, result, solution["predicted"])["method"] == "model"


def test_bridge_reports_both_covariances_and_uses_the_robust_one(two_years):
    estimate = read(two_years["out"] / "bridge", "estimate.json")
    assert estimate["covariance_method"] == "robust"
    alternatives = estimate["covariance_alternatives"]
    assert estimate["standard_error"] == pytest.approx(alternatives["robust"]["standard_error"], rel=1e-9)
    assert set(alternatives) == {"model", "robust", "note"}
    card = read(two_years["out"], "calibration_card.json")
    assert card["joint_region"]["covariance_method"] == "robust"


def test_holdout_is_judged_against_the_prediction_band(world, two_years):
    band = read(two_years["out"] / "bridge", "holdout_band.json")
    assert band["status"] == "consistent" and [m["period"] for m in band["months"]] == HOLDOUT
    assert all(m["within_95"] and m["sd_kWh"] >= 0.001 * m["predicted_kWh"] for m in band["months"])
    folder = world["folder"] / "holdout_band"
    folder.mkdir()
    observed = pd.read_csv(world["gas"])
    shifted = observed.interval_start.str[:7].isin(HOLDOUT)
    observed.loc[shifted, "energy_kWh"] = observed.loc[shifted, "energy_kWh"].astype(float) * 1.15
    observed.to_csv(folder / "gas.csv", index=False)
    out = cal.calibrate(bridge_config(folder, folder / "gas.csv", world["periods1"], budget=4), folder / "out")
    band = read(out / "bridge", "holdout_band.json")
    assert band["status"] == "inconsistent" and band["p_value"] < 0.05
    assert "holdout_outside_prediction_band" in {w["code"] for w in read(out / "bridge", "checks.json")}
    card = read(out, "calibration_card.json")
    assert card["holdout"]["prediction_band"] == "inconsistent"
    assert "Holdout against the 95 % prediction band: **inconsistent**" in (out / "calibration_card.md").read_text(
        encoding="utf-8")


def test_a_wrong_fixed_ahu_flow_is_flagged_in_the_excluded_months(world, two_years):
    """D3: the truth has 1.3 x the AHU flow; infiltration and set point absorb the winter, not the summer."""
    assert "excluded_month_misfit" not in {w["code"] for w in read(two_years["out"] / "bridge", "checks.json")}
    folder = world["folder"] / "wrong_flow"
    truth = truth_rows(load_setup(SETUP), {2023: EPW}, folder, values=dict(TRUTH, ventilation_flow_scale=1.3))
    gas = observations(truth, folder / "gas.csv", {"1/gas": "imported_natural_gas_kWh"})
    out = cal.calibrate(bridge_config(folder, gas, world["periods1"], budget=4,
                                      bridge=dict(meter_efficiency_relative_sd=0.0)), folder / "out")
    flags = [w for w in read(out / "bridge", "checks.json") if w["code"] == "excluded_month_misfit"]
    assert len(flags) == 1 and flags[0]["mean_relative_residual"] > 0.05
    assert set(flags[0]["months"]) <= {f"2023-{m:02d}" for m in range(5, 11)}
    assert "excluded_month_misfit" in read(out / "bridge", "reference_annual.json")["model_form"]["flags"]


def test_consistency_at_a_bound_is_not_reported_as_converged():
    """D4: the auxiliary estimate clipped at a bound gives a zero gap there without identifying anything."""
    from dt_prototype.calibration_bridge import indirect as ind
    x = np.linspace(-1, 1, 12)
    X = np.column_stack([np.ones_like(x), x])
    problem = est.Problem(names=["a", "b"], low=np.array([0.0, 0.0]), high=np.array([1.0, 1.0]),
                          observed=X @ np.array([1.4, 0.5]), series=np.array(["s"] * len(x)), predict=lambda t: X @ t)
    solution = est.solve(problem, np.array([0.5, 0.5]), max_iterations=20)
    assert solution["theta"][0] == pytest.approx(1.0)
    result = est.uncertainty(problem, solution["theta"], solution["predicted"])
    out = ind.run(problem, solution["theta"], result["covariance"], result["weights"], lambda t, tag: X @ t, 1, 20, 6, 8)
    assert out["stop_reason"] == "at_bound" and out["at_bound"] == ["a"]
    inside = est.Problem(names=["a", "b"], low=np.array([0.0, 0.0]), high=np.array([1.0, 1.0]),
                         observed=X @ np.array([0.6, 0.5]), series=np.array(["s"] * len(x)), predict=lambda t: X @ t)
    solution = est.solve(inside, np.array([0.5, 0.5]), max_iterations=20)
    result = est.uncertainty(inside, solution["theta"], solution["predicted"])
    out = ind.run(inside, solution["theta"], result["covariance"], result["weights"], lambda t, tag: X @ t, 1, 20, 6, 8)
    assert out["stop_reason"] == "converged" and out["at_bound"] == []


def test_dhw_scale_with_solar_thermal_is_refused_with_a_hint(tmp_path):
    """D5: Test building 5 (id 21) has solar-thermal DHW; a dhw_scale step changes the collector regime."""
    setup = ROOT / "configs" / "existing_dataset_setup.json"
    rows = []
    for month in range(1, 13):
        start = pd.Timestamp(f"2023-{month:02d}-01")
        rows.append(dict(series_id="21/gas", interval_start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                         interval_end=(start + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%dT%H:%M:%S"),
                         energy_kWh="100000.0"))
    pd.DataFrame(rows).to_csv(tmp_path / "gas.csv", index=False)
    meta = dict(GAS, building_id="21")
    path = bridge_config(tmp_path, tmp_path / "gas.csv", [dict(year=2023, weather=dict(epw=str(EPW)))], setup=setup,
                         series={"21/gas": meta}, representation="native_single_zone", budget=4,
                         parameters=[PARAMETERS[0], dict(name="dhw_scale", low=0.5, high=2.0, start=1.0)],
                         bridge=dict(meter_efficiency_relative_sd=0.0))
    with pytest.raises(ValueError, match="solar-thermal DHW"):
        cal.calibrate(path, tmp_path / "out")


def test_consistency_warnings_separate_an_unidentified_point_from_an_iteration_limit():
    from dt_prototype.calibration_bridge.run import consistency_warnings
    base = dict(stop_reason="converged", binding_status="computed", at_bound=[], iterations=[dict(max_gap_in_sd=0.01)])
    assert consistency_warnings(None) == [] and consistency_warnings(base) == []
    at_bound = consistency_warnings(dict(base, stop_reason="at_bound", binding_status="singular",
                                         at_bound=["ventilation_flow_scale"]))
    assert [w["code"] for w in at_bound] == ["consistency_unreliable"] and at_bound[0]["at_bound"] == ["ventilation_flow_scale"]
    assert [w["code"] for w in consistency_warnings(dict(base, binding_status="budget"))] == ["consistency_unreliable"]
    limit = consistency_warnings(dict(base, stop_reason="iterations", iterations=[dict(max_gap_in_sd=0.4)]))
    assert [w["code"] for w in limit] == ["consistency_not_converged"] and limit[0]["value"] == 0.4


def test_card_shows_the_cross_check_note_as_its_own_sentence(two_years):
    """Section 10 dry run: the inverse-sd note was joined to the cross-check line in lower case and without a full stop."""
    from dt_prototype.calibration_bridge.card import CARD_JSON, markdown
    card = read(two_years["out"], CARD_JSON)
    note = "the inverse prediction carries no uncertainty and none is assumed: the test uses the bridge uncertainty only"
    card["reference"]["cross_check"] = dict(status="consistent", difference_kWh=2736.0, limit_kWh=3748.0,
                                            inverse_sd_note=note)
    line = next(text for text in markdown(card).splitlines() if text.startswith("Cross-check with the inverse model"))
    assert line == ("Cross-check with the inverse model: **consistent** (difference 2736 kWh, limit 3748 kWh). "
                    "The inverse prediction carries no uncertainty and none is assumed: the test uses the bridge "
                    "uncertainty only.")
    card["reference"]["cross_check"] = dict(status="consistent", difference_kWh=2736.0, limit_kWh=3748.0,
                                            inverse_sd_note=None)
    line = next(text for text in markdown(card).splitlines() if text.startswith("Cross-check with the inverse model"))
    assert line.endswith("limit 3748 kWh).")
