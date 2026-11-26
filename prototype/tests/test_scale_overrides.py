"""WP-C2: scale overrides of library inputs (opaque U, window U, electric gains, DHW, heating generation,
mechanical ventilation flow, AHU heat recovery)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype import calibration as cal
from dt_prototype import study
from dt_prototype.calibration_bridge import extract as ex
from dt_prototype.common import input_scaling
from dt_prototype.common.building_facts import project_facts
from dt_prototype.common.project import ProjectInputs
from dt_prototype.preparation import OVERRIDES, load_setup, prepare_setup

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "configs" / "parametric_example.json"
SCALES = ("opaque_u_scale", "window_u_scale", "electric_gains_scale", "dhw_scale", "heating_generation_scale",
          "ventilation_flow_scale")
NEW = SCALES + ("ahu_heat_recovery_eff",)
REPRESENTATION = "sum_of_independent_zones"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(folder: Path, overrides: dict, engine="Monthly_SS", model=None, setup=SETUP) -> pd.DataFrame:
    energy = ex.energy_run(load_setup(setup), overrides, folder, engine, model)
    monthly = pd.read_csv(energy / "energy_monthly.csv", dtype={"building_id": str})
    return monthly[(monthly.building_id == "1") & (monthly.representation == REPRESENTATION)].reset_index(drop=True)


def facts(folder: Path) -> pd.Series:
    table = project_facts(ProjectInputs.load(folder / "project.json"))
    return table[(table.building_id == "1") & (table.zone_id == "")].set_index("fact_id").value


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    folder = tmp_path_factory.mktemp("scale_base")
    inputs = prepare_setup(load_setup(SETUP), folder / "inputs", {})
    return dict(folder=folder, inputs=inputs, monthly=run(folder / "run", {}))


def tabula_setup(folder: Path) -> Path:
    """The parametric building with the u_value + mass_class envelope library (written in tmp)."""
    project = json.loads((ROOT / "configs" / "example.json").read_text(encoding="utf-8"))
    for key, value in project["inputs"].items():
        if isinstance(value, str) and value.startswith(".."):
            project["inputs"][key] = str((ROOT / "configs" / value).resolve())
    project["inputs"]["envelopes"] = str(ROOT / "data" / "examples" / "archetypes_tabula_like.json")
    (folder / "project.json").write_text(json.dumps(project), encoding="utf-8")
    setup = json.loads(SETUP.read_text(encoding="utf-8"))
    setup.update(project_config=str(folder / "project.json"), energy_config=str(ROOT / "configs" / "energy_example.json"))
    (folder / "setup.json").write_text(json.dumps(setup), encoding="utf-8")
    return folder / "setup.json"


# --------------------------------------------------------------------------------------------- #
# 1. s = 1 changes nothing
# --------------------------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", SCALES)
def test_unit_scale_changes_nothing(base, tmp_path, name):
    inputs = prepare_setup(load_setup(SETUP), tmp_path / "inputs", {name: 1.0})
    for relative in ("energy.json", "sources/envelopes.json", "sources/schedules.json", "geometry"):
        a, b = base["inputs"] / relative, inputs / relative
        if a.is_dir():
            assert sorted(sha(p) for p in a.rglob("*") if p.is_file()) == sorted(sha(p) for p in b.rglob("*") if p.is_file())
        else:
            assert sha(a) == sha(b), relative
    preparation = json.loads((inputs / "preparation.json").read_text(encoding="utf-8"))
    assert preparation["overrides"] == {name: 1.0}
    pd.testing.assert_frame_equal(run(tmp_path / "run", {name: 1.0}).drop(columns=["run_id"], errors="ignore"),
                                  base["monthly"].drop(columns=["run_id"], errors="ignore"))


def test_unit_scale_is_identical_for_the_dynamic_engine(tmp_path):
    a = run(tmp_path / "a", {}, "Dynamic_RC", "5R1C")
    b = run(tmp_path / "b", {"opaque_u_scale": 1.0, "electric_gains_scale": 1.0}, "Dynamic_RC", "5R1C")
    pd.testing.assert_frame_equal(a.drop(columns=["run_id"], errors="ignore"), b.drop(columns=["run_id"], errors="ignore"))


# --------------------------------------------------------------------------------------------- #
# 2-3. Envelope U
# --------------------------------------------------------------------------------------------- #
@pytest.mark.parametrize("library", ["layers", "u_value"])
@pytest.mark.parametrize("s", [0.5, 1.7])
def test_opaque_u_scale_multiplies_the_air_to_air_u(tmp_path, library, s):
    setup = SETUP if library == "layers" else tabula_setup(tmp_path)
    reference = prepare_setup(load_setup(setup), tmp_path / "ref", {})
    scaled = prepare_setup(load_setup(setup), tmp_path / "scaled", {"opaque_u_scale": s})
    f0, f1 = facts(reference), facts(scaled)
    for key in ("u_mean_wall_W_m2K", "u_mean_roof_W_m2K", "u_mean_floor_W_m2K"):
        assert f1[key] == pytest.approx(s * f0[key], rel=1e-12)
    assert f1["u_mean_window_W_m2K"] == pytest.approx(f0["u_mean_window_W_m2K"], rel=1e-15)
    env0 = json.loads((reference / "sources" / "envelopes.json").read_text(encoding="utf-8"))
    env1 = json.loads((scaled / "sources" / "envelopes.json").read_text(encoding="utf-8"))
    env0, env1 = env0.get("envelopes", env0), env1.get("envelopes", env1)
    key = load_setup(SETUP)["building"]["envelope"]
    for element in input_scaling.OPAQUE_ELEMENTS:
        if "layers" in env0[key][element]:
            for a, b in zip(env0[key][element]["layers"], env1[key][element]["layers"]):
                assert (a["thickness"], a["density"], a["specific_heat"]) == (b["thickness"], b["density"], b["specific_heat"])
        else:
            assert env1[key][element]["mass_class"] == env0[key][element]["mass_class"]
    assert env1[key]["int_wall"] == env0[key]["int_wall"]  # internal elements untouched


def test_opaque_u_scale_above_the_film_limit_is_refused_with_the_limit():
    element = {"layers": [{"thickness": 0.2, "conductivity": 1.0, "density": 1800, "specific_heat": 900}]}
    u_raw = 1.0 / (0.2 + input_scaling.film_resistance("ExtWall"))
    limit = 1.0 / (u_raw * input_scaling.film_resistance("ExtWall"))
    with pytest.raises(ValueError, match=f"at most s = {limit:.6g}"):
        input_scaling.scale_construction_u(element, "ExtWall", limit * 1.01)
    scaled = input_scaling.scale_construction_u(element, "GroundFloor", 2.0)
    r = scaled["layers"][0]["thickness"] / scaled["layers"][0]["conductivity"]
    f = input_scaling.film_resistance("GroundFloor")
    assert 1.0 / (r + f) == pytest.approx(2.0 / (0.2 + f), rel=1e-12)
    assert element["layers"][0]["conductivity"] == 1.0  # input not mutated


def test_window_u_scale_leaves_glass_and_frame(tmp_path):
    reference = prepare_setup(load_setup(SETUP), tmp_path / "ref", {})
    scaled = prepare_setup(load_setup(SETUP), tmp_path / "scaled", {"window_u_scale": 0.6})
    assert facts(scaled)["u_mean_window_W_m2K"] == pytest.approx(0.6 * facts(reference)["u_mean_window_W_m2K"], rel=1e-12)
    key = load_setup(SETUP)["building"]["envelope"]
    w0 = json.loads((reference / "sources" / "envelopes.json").read_text(encoding="utf-8"))
    w1 = json.loads((scaled / "sources" / "envelopes.json").read_text(encoding="utf-8"))
    w0, w1 = w0.get("envelopes", w0)[key]["window"], w1.get("envelopes", w1)[key]["window"]
    assert {k: v for k, v in w0.items() if k != "u_value"} == {k: v for k, v in w1.items() if k != "u_value"}


# --------------------------------------------------------------------------------------------- #
# 4-6. Gains, DHW, generation
# --------------------------------------------------------------------------------------------- #
@pytest.mark.parametrize("engine,model", [("Monthly_SS", None), ("Dynamic_RC", "5R1C")])
def test_electric_gains_scale(tmp_path, engine, model):
    a = run(tmp_path / "a", {}, engine, model)
    b = run(tmp_path / "b", {"electric_gains_scale": 1.3}, engine, model)
    np.testing.assert_allclose(b.appliances_kWh, 1.3 * a.appliances_kWh, rtol=1e-12)
    schedules = json.loads((tmp_path / "b" / "inputs" / "sources" / "schedules.json").read_text(encoding="utf-8"))
    original = json.loads((tmp_path / "a" / "inputs" / "sources" / "schedules.json").read_text(encoding="utf-8"))
    for use, entry in schedules["end_uses"].items():
        for key in ("appliances", "lighting"):
            if isinstance(entry.get(key), dict) and "radiant_fraction" in entry[key]:
                assert entry[key]["radiant_fraction"] == original["end_uses"][use][key]["radiant_fraction"]


def test_dhw_scale(base, tmp_path):
    b = run(tmp_path / "b", {"dhw_scale": 1.4})
    np.testing.assert_allclose(b.dhw_kWh, 1.4 * base["monthly"].dhw_kWh, rtol=1e-12)


def test_heating_generation_scale_divides_delivered_heating(base, tmp_path):
    b = run(tmp_path / "b", {"heating_generation_scale": 1.1})
    a = base["monthly"]
    np.testing.assert_allclose(b.zone_heating_kWh, a.zone_heating_kWh, rtol=1e-12)
    for service in ("zone_heating", "ahu_heating"):
        mask = a[f"{service}_kWh"] > 0
        np.testing.assert_allclose(b[f"{service}_delivered_kWh"][mask], a[f"{service}_delivered_kWh"][mask] / 1.1, rtol=1e-12)


def test_heating_technology_shared_with_dhw_is_refused(tmp_path):
    energy = json.loads((ROOT / "configs" / "energy_example.json").read_text(encoding="utf-8"))
    services = energy["buildings"]["1"]["services"]
    services["dhw"] = services["zone_heating"]
    (tmp_path / "energy.json").write_text(json.dumps(energy), encoding="utf-8")
    with pytest.raises(ValueError, match="also serves 'dhw'"):
        prepare_setup(load_setup(SETUP), tmp_path / "inputs",
                      {"heating_generation_scale": 1.1, "energy_config": str(tmp_path / "energy.json")})


# --------------------------------------------------------------------------------------------- #
# AHU: ventilation flow and heat recovery
# --------------------------------------------------------------------------------------------- #
def test_ventilation_flow_scale_scales_the_ahu_coil(base, tmp_path):
    b = run(tmp_path / "b", {"ventilation_flow_scale": 1.3})
    a = base["monthly"]
    assert a.ahu_heating_kWh.sum() > 0
    np.testing.assert_allclose(b.ahu_heating_kWh, 1.3 * a.ahu_heating_kWh, rtol=1e-12)


def test_ahu_heat_recovery_reaches_the_coil_formula(tmp_path):
    from dt_prototype.Monthly_SS.simulation.config import SimulationConfig, season_mask
    from dt_prototype.Monthly_SS.simulation.models.model_5r1c import Model5R1C
    from dt_prototype.Monthly_SS.simulation.quasi_steady_state import _ahu_sensible_balance
    from dt_prototype.common.constants import AIR_SPECIFIC_HEAT
    inputs = prepare_setup(load_setup(SETUP), tmp_path / "inputs", {"ahu_heat_recovery_eff": 0.8})
    project = ProjectInputs.load(inputs / "project.json")
    district = project.preprocess()
    config = SimulationConfig(**{k: tuple(v) if k.endswith("_season") else v
                                 for k, v in project.configuration["operating"].items()})
    checked = 0
    for index, zone_input in enumerate(district.buildings[0].zones):
        zone = Model5R1C(district.buildings[0], district.weather, config, zone_index=index).zone
        if zone.ahu is None:
            continue
        assert zone.ahu["sensible_recovery_eff"] == 0.8
        te = district.weather.df.temp_air.to_numpy()
        heating, cooling = season_mask(district.weather.df.index, config.heating_season), \
            season_mask(district.weather.df.index, config.cooling_season)
        supply, coil, _ = _ahu_sensible_balance(zone, te, heating, cooling, 21.0, 26.0, config)
        ratio = zone.ahu.get("outdoor_air_ratio", 1.0) if config.ahu_mode == "extended" else 1.0
        t_return = np.full_like(te, 0.5 * (21.0 + 26.0))
        t_return[cooling], t_return[heating] = 26.0, 21.0
        mixed = ratio * (te + 0.8 * (t_return - te)) + (1 - ratio) * t_return
        expected = zone.ventilation_mass_flow * AIR_SPECIFIC_HEAT * (supply - mixed)
        np.testing.assert_allclose(coil, expected, rtol=1e-12, atol=1e-9)
        checked += 1
    assert checked >= 1


# --------------------------------------------------------------------------------------------- #
# 7. Bounds and types
# --------------------------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", SCALES)
@pytest.mark.parametrize("value", [0, -1.0, 10.5, math.nan, True])
def test_invalid_scales_are_refused(tmp_path, name, value):
    with pytest.raises(ValueError, match=f"Invalid {name}"):
        prepare_setup(load_setup(SETUP), tmp_path / "inputs", {name: value})


@pytest.mark.parametrize("value", [-0.1, 0.96, True, math.inf])
def test_invalid_heat_recovery_is_refused(tmp_path, value):
    with pytest.raises(ValueError, match="Invalid ahu_heat_recovery_eff"):
        prepare_setup(load_setup(SETUP), tmp_path / "inputs", {"ahu_heat_recovery_eff": value})


# --------------------------------------------------------------------------------------------- #
# 8. Pipeline integration and registry of names
# --------------------------------------------------------------------------------------------- #
def test_names_are_overrides_study_numbers_and_bridge_groups():
    assert set(NEW) <= OVERRIDES and set(NEW) <= study.NUMBERS
    assert set(ex.GROUPS) <= study.NUMBERS
    assert ex.SUPPORTED | set(ex.LATER) == set(ex.GROUPS)


def _gas_observations(monthly: pd.DataFrame, path: Path) -> Path:
    rows = []
    for item in monthly.itertuples():
        start = pd.Timestamp(item.period_id + "-01")
        rows.append(dict(series_id="1/gas", interval_start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                         interval_end=(start + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%dT%H:%M:%S"),
                         energy_kWh=repr(float(item.imported_natural_gas_kWh))))
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _config(folder: Path, measured: Path, **changes) -> Path:
    data = dict(schema_version="1.0", calibration_id="scale_test", method="signature", setup=str(SETUP),
                engine="Monthly_SS", diagnostics="core", representation=REPRESENTATION,
                measured=dict(observations=str(measured), clock={"convention": "standard", "timezone": "Etc/GMT-1"},
                              series={"1/gas": dict(source_type="simulated", source_id="truth", building_id="1",
                                                    carrier="natural_gas", meter_boundary_id="natural_gas_import")}),
                parameters=[dict(name="dhw_scale", low=0.3, high=3.0, start=0.8, feature="base_load")],
                objective="cvrmse_monthly", budget=8, holdout_months=["2023-11", "2023-12"], tolerance_pct=1.0,
                acceptance=dict(maximum_abs_NMBE_pct=5, maximum_CV_RMSE_pct=15, minimum_holdout_months=2))
    data.update(changes)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "calibration.json").write_text(json.dumps(data), encoding="utf-8")
    return folder / "calibration.json"


def test_signature_calibration_recovers_a_dhw_scale(tmp_path):
    """The signature method converges on its feature (0.5 %). Here the 5P base load is only partly DHW
    (AHU reheat and the heating intercept are in it too), so the parameter tolerance is wider (3 %)."""
    truth = run(tmp_path / "truth", {"dhw_scale": 1.4})
    out = cal.calibrate(_config(tmp_path, _gas_observations(truth, tmp_path / "gas.csv")), tmp_path / "out")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["method_details"]["stop_reason"] == "converged"
    assert manifest["best"]["values"]["dhw_scale"] == pytest.approx(1.4, rel=0.03)
    candidates = pd.read_csv(out / "candidates.csv")
    best = candidates[candidates.candidate_id == manifest["best"]["candidate_id"]].iloc[0]
    assert best.simulated_base_load == pytest.approx(manifest["method_details"]["measured_signature"]["base_load"],
                                                     rel=0.005)


def test_sampled_calibration_samples_and_runs_scale_columns(tmp_path):
    truth = run(tmp_path / "truth", {})
    parameters = [dict(name="dhw_scale", low=0.5, high=2.0, start=1.0),
                  dict(name="ventilation_flow_scale", low=0.5, high=2.0, start=1.0)]
    out = cal.calibrate(_config(tmp_path, _gas_observations(truth, tmp_path / "gas.csv"), method="sampled", seed=4,
                                budget=3, parameters=parameters), tmp_path / "out")
    candidates = pd.read_csv(out / "candidates.csv")
    assert len(candidates) == 3 and {"dhw_scale", "ventilation_flow_scale"} <= set(candidates)
    assert candidates.dhw_scale.nunique() == 3
