"""Inputs of the ASHRAE 140-2007 BESTEST cases: specification data and equivalences.

These checks do not run an annual simulation. They establish that the generated
inputs carry the quantities of the Standard, and that each equivalent input does
what its definition says.
"""
import csv
import json
import math

import numpy as np
import pytest

from dt_prototype.common.project import ProjectInputs
from dt_prototype.Dynamic_RC.simulation.zone import build_zone
from scripts.bestest import build_cases as bc
from scripts.bestest.run_cases import classify, load_reference

SPEC = bc.load_spec()
CASES = bc.load_cases()
EXPECTED_CASES = ["600", "620", "640", "650", "900", "920", "940", "950", "195",
                  "600FF", "650FF", "900FF", "950FF"]


def _u_standard(key, emittance="emittance_0.9", exterior=True):
    coefficients = SPEC["surface_coefficients_W_m2K"][emittance]
    layers = SPEC["constructions_inside_to_outside"][key]
    r = 1 / coefficients["interior"] + sum(l["thickness"] / l["conductivity"] for l in layers)
    return 1 / (r + (1 / coefficients["exterior_opaque"] if exterior else 0.0))


def test_case_list_and_reference_coverage():
    assert list(CASES) == EXPECTED_CASES
    reference = load_reference()
    for case_id, case in CASES.items():
        outputs = ({"max_temperature", "min_temperature", "mean_temperature"} if case["control"] == "free_float"
                   else {"annual_heating", "annual_cooling", "peak_heating", "peak_cooling"})
        assert {o for c, o in reference if c == case_id} == outputs
    assert all(r["minimum"] <= r["maximum"] for r in reference.values())


def test_geometry_of_the_standard():
    g = SPEC["geometry"]
    assert g["floor_area_m2"] == g["width_east_west_m"] * g["depth_north_south_m"] == 48.0
    assert g["volume_m3"] == pytest.approx(48.0 * 2.7)
    assert sum(g["wall_area_m2"].values()) == pytest.approx(2 * (8 + 6) * 2.7)
    assert sum(g["window_area_m2"]["south"].values()) == sum(g["window_area_m2"]["east_west"].values()) == 12.0


@pytest.mark.parametrize("key, exterior, printed_u", [
    ("lw_wall", True, 0.514), ("lw_roof", True, 0.318), ("lw_floor", False, 0.039),
    ("hw_wall", True, 0.512), ("hw_floor", False, 0.039)])
def test_layers_reproduce_the_printed_transmittances(key, exterior, printed_u):
    """Tables 1 and 11 print U to three decimals; the transcribed layers must give the same."""
    assert _u_standard(key, exterior=exterior) == pytest.approx(printed_u, abs=5e-4)
    printed_r = SPEC["air_to_air_total_R_m2K_W"][key]
    assert 1 / _u_standard(key, exterior=exterior) == pytest.approx(printed_r, abs=2e-3)


def test_summary_conductances_of_table_1():
    """Table 1 summary: wall 32.715, roof 15.253, floor 1.892, window 36.000 W/K."""
    assert 63.6 * _u_standard("lw_wall") == pytest.approx(32.715, abs=0.01)
    assert 48.0 * _u_standard("lw_roof") == pytest.approx(15.253, abs=0.01)
    assert 48.0 * _u_standard("lw_floor", exterior=False) == pytest.approx(1.892, abs=0.01)
    assert 12.0 * SPEC["window"]["u_value_W_m2K"] == 36.0


def test_glazing_table_interpolation():
    table = SPEC["window"]["angular_shgc"]
    for angle, value in zip(table["angle_deg"], table["shgc"]):
        assert bc.shgc_at_cosine(math.cos(math.radians(angle)), SPEC) == pytest.approx(value, abs=1e-12)
    hemispherical = bc.hemispherical_shgc(SPEC)
    assert 0.65 < hemispherical < SPEC["window"]["shgc_normal"]
    # Independent quadrature in the incidence angle instead of its cosine.
    theta = np.linspace(0, math.pi / 2, 200001)
    integrand = bc.shgc_at_cosine(np.cos(theta), SPEC) * np.sin(2 * theta)
    quadrature = float(np.sum((integrand[1:] + integrand[:-1]) / 2) * (theta[1] - theta[0]))
    assert hemispherical == pytest.approx(quadrature, abs=1e-6)


@pytest.mark.parametrize("case_id, orientations", [("600", {"S": 75.6}), ("620", {"E": 37.8, "W": 37.8})])
def test_window_to_wall_ratio_equivalence(case_id, orientations):
    facade = bc.facade_assignment(CASES[case_id], SPEC)
    assert facade["window_to_wall_ratio"] == pytest.approx(12.0 / 75.6)
    assert {s["orientation"]: s["area_m2"] for s in facade["model_wall_surfaces"]} == pytest.approx(orientations)
    assert facade["check_total_glazed_area_m2"] == pytest.approx(12.0)
    assert facade["check_total_opaque_area_m2"] == pytest.approx(63.6)
    specified = SPEC["geometry"]["window_area_m2"][CASES[case_id]["windows"]]
    for surface in facade["model_wall_surfaces"]:   # glazing area and orientation are exact
        assert surface["glazed_area_m2"] == pytest.approx(specified[surface["orientation"]])


def test_case_195_keeps_the_real_walls_without_windows():
    facade = bc.facade_assignment(CASES["195"], SPEC)
    assert facade["window_to_wall_ratio"] == 0.0
    assert {s["orientation"]: s["area_m2"] for s in facade["model_wall_surfaces"]} == SPEC["geometry"]["wall_area_m2"]


@pytest.mark.parametrize("case_id, key, kind", [("600", "lw_wall", "ExtWall"), ("600", "lw_roof", "Roof"),
                                                ("900", "hw_wall", "ExtWall"), ("195", "lw_wall", "ExtWall"),
                                                ("195", "lw_roof", "Roof")])
def test_surface_coefficient_equivalence(case_id, key, kind):
    from dt_prototype.common.constants import SURFACE_HEAT_TRANSFER_COEF as films
    specified, steps0 = bc.construction_layers(key, kind, CASES[case_id], SPEC, "S0")
    assert specified == SPEC["constructions_inside_to_outside"][key] and not steps0["adjusted"]
    layers, steps = bc.construction_layers(key, kind, CASES[case_id], SPEC, "S1")
    r_software = 1 / films[kind]["inside"] + sum(l["thickness"] / l["conductivity"] for l in layers) + 1 / films[kind]["outside"]
    emittance = "emittance_0.1" if case_id == "195" else "emittance_0.9"
    assert 1 / r_software == pytest.approx(_u_standard(key, emittance), rel=1e-12)
    changed = [a["material"] for a, b in zip(layers, specified) if a["thickness"] != b["thickness"]]
    assert changed == [steps["insulation_material"]]   # only the insulation layer moves


def test_schedules_follow_the_control_strategies():
    setback, _ = bc.schedule(CASES["640"], SPEC)
    assert setback["heating_setpoint"]["weekday"] == [10.0] * 7 + [20.0] * 16 + [10.0]
    assert setback["cooling_setpoint"] == 27.0 and setback["ventilation_ach"] == 0.0
    vent, steps = bc.schedule(CASES["650"], SPEC)
    ach = 1400.0 / 129.6
    assert steps["vent_fan_ach"] == pytest.approx(ach) and ach == pytest.approx(10.8, abs=0.01)
    assert vent["ventilation_ach"]["weekday"] == pytest.approx([ach] * 7 + [0.0] * 11 + [ach] * 6)
    assert vent["heating_setpoint"] == bc.OFF_LOW_C
    assert vent["cooling_setpoint"]["weekday"] == [bc.OFF_HIGH_C] * 7 + [27.0] * 11 + [bc.OFF_HIGH_C] * 6
    free, _ = bc.schedule(CASES["650FF"], SPEC)
    assert (free["heating_setpoint"], free["cooling_setpoint"]) == (bc.OFF_LOW_C, bc.OFF_HIGH_C)
    assert free["ventilation_ach"] == vent["ventilation_ach"]
    base, _ = bc.schedule(CASES["600"], SPEC)
    assert base["appliances"]["weekday"] == pytest.approx([200.0 / 48.0] * 24)
    assert base["appliances"]["radiant_fraction"] == 0.6
    conduction, _ = bc.schedule(CASES["195"], SPEC)
    assert "appliances" not in conduction
    assert (conduction["heating_setpoint"], conduction["cooling_setpoint"]) == (20.0, 20.0)


def test_classification_rule():
    assert classify(5.0, 4.296, 5.709, "MWh") == ("within", 0.0, 0.0)
    assert classify(5.709, 4.296, 5.709, "MWh")[0] == "within"
    assert classify(5.709 * 1.049, 4.296, 5.709, "MWh")[0] == "borderline"
    assert classify(5.709 * 1.051, 4.296, 5.709, "MWh")[0] == "outside"
    assert classify(4.296 * 0.951, 4.296, 5.709, "MWh")[0] == "borderline"
    assert classify(-23.4, -23.0, -21.0, "degC")[0] == "borderline"
    assert classify(-23.6, -23.0, -21.0, "degC")[0] == "outside"
    assert classify(0.0, 0.0, 0.0, "MWh")[0] == "within"
    assert classify(0.01, 0.0, 0.0, "MWh")[0] == "outside"
    status, distance, percentage = classify(4.5837, 4.167, 4.167, "MWh")
    assert status == "single_reference" and percentage == pytest.approx(10.0, abs=0.01)


def test_deviation_register_is_well_formed():
    with (bc.DATA / "deviation_register.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len({r["id"] for r in rows}) == len(rows) >= 12
    assert {r["kind"] for r in rows} <= {"equivalent input", "equivalent method", "standard instruction",
                                         "permanent deviation", "direct"}
    assert all(r["standard_reference"].strip() and r["expected_effect"].strip() for r in rows)


# --------------------------------------------------------------------------- #
# Checks that need the DRYCOLD weather file
# --------------------------------------------------------------------------- #
@pytest.mark.bestest
def test_weather_matches_table_a1_1(drycold):
    summary = SPEC["site"]["weather_summary"]
    frame = bc.hourly_weather(str(drycold)).df
    assert len(frame) == 8760
    assert frame["temp_air"].mean() == pytest.approx(summary["mean_dry_bulb_C"], abs=0.01)
    assert frame["temp_air"].min() == pytest.approx(summary["min_dry_bulb_C"], abs=0.02)
    assert frame["temp_air"].max() == pytest.approx(summary["max_dry_bulb_C"], abs=0.02)
    assert frame["ghi"].sum() / 1000 == pytest.approx(summary["global_horizontal_kWh_m2"], rel=2e-4)
    assert frame["dni"].sum() / 1000 == pytest.approx(summary["direct_normal_kWh_m2"], rel=2e-4)


@pytest.mark.bestest
def test_equivalent_absorptance_conserves_absorbed_solar(drycold):
    weather = bc.hourly_weather(str(drycold))
    for case_id in ("600", "620"):
        facade = bc.facade_assignment(CASES[case_id], SPEC)
        steps = bc.equivalent_absorptance(facade, SPEC, weather, 0.6)
        absorbed_specified = 0.6 * steps["specified_incident_on_opaque_walls_kWh"]
        absorbed_model = steps["equivalent_absorptance"] * steps["model_incident_on_opaque_walls_kWh"]
        assert absorbed_model == pytest.approx(absorbed_specified, rel=1e-12)
        assert 0.0 < steps["equivalent_absorptance"] < 0.6   # window facades receive more sun than the mean


@pytest.mark.bestest
def test_seasonal_glazing_factors(drycold):
    weather = bc.hourly_weather(str(drycold))
    south = bc.glazing_seasonal_factors(bc.facade_assignment(CASES["600"], SPEC), SPEC, weather)
    east_west = bc.glazing_seasonal_factors(bc.facade_assignment(CASES["620"], SPEC), SPEC, weather)
    for factors in (south, east_west):
        assert 0.7 < factors["shading_coef_summer"] <= 1.0 and 0.7 < factors["shading_coef_winter"] <= 1.0
    # High summer sun strikes a south window at grazing angles: stronger reduction than in winter.
    assert south["shading_coef_summer"] < south["shading_coef_winter"]
    # By construction the software formula with the factor returns the Table 7 energy.
    for season in ("summer", "winter"):
        energy = south["transmitted_kWh"][season]
        assert south[f"shading_coef_{season}"] * energy["software"] == pytest.approx(energy["table7"], rel=1e-12)


@pytest.mark.bestest
@pytest.mark.parametrize("case_id, input_set", [("600", "S0"), ("600", "S1"), ("920", "S1"), ("195", "S1"), ("650FF", "S0")])
def test_generated_case_loads_with_the_specified_quantities(case_id, input_set, drycold, tmp_path):
    project_path = bc.build_case(case_id, input_set, "5R1C", 1, drycold, tmp_path / "case")
    project = ProjectInputs.load(project_path)
    district = project.preprocess()
    building = district.buildings[0]
    zone = build_zone(building, district.weather)
    case = CASES[case_id]
    windows = SPEC["geometry"]["window_area_m2"][case["windows"]]
    glazed = {round(s.azimuth): s.glazed_area for s in zone.surfaces if s.glazed_area > 0}
    assert glazed == pytest.approx({round(SPEC["geometry"]["azimuth_deg"][o]): a for o, a in windows.items()})
    walls = [s for s in zone.surfaces if s.surface_type == "ExtWall"]
    assert sum(s.opaque_area for s in walls) == pytest.approx(75.6 - sum(windows.values()))
    assert zone.net_floor_area == 48.0 and zone.volume == pytest.approx(129.6)
    floor = next(s for s in zone.surfaces if s.surface_type == "GroundFloor")
    assert not floor.is_external                                    # adiabatic, deviation D06
    wall_ua = sum(s.opaque_area * s.construction.u_value for s in walls)
    roof = next(s for s in zone.surfaces if s.surface_type == "Roof")
    if input_set == "S1":
        emittance = "emittance_0.1" if case_id == "195" else "emittance_0.9"
        wall_key = SPEC["mass_series"][case["mass"]]["wall"]
        assert wall_ua == pytest.approx(sum(s.opaque_area for s in walls) * _u_standard(wall_key, emittance), rel=1e-9)
        assert roof.construction.u_value == pytest.approx(_u_standard("lw_roof", emittance), rel=1e-9)
    air = 129.6 * 1.2 / 3600.0
    expected_infiltration = 0.0 if case["infiltration"] == "no" else 0.41 * air
    assert zone.infiltration_mass_flow == pytest.approx(np.full(8760, expected_infiltration))
    gains = zone.gains_convective + zone.gains_radiative
    assert gains == pytest.approx(np.full(8760, 0.0 if case["internal_gains"] == "no" else 200.0))
    if case["internal_gains"] == "yes":
        assert zone.gains_radiative[0] == pytest.approx(120.0)
    if case["night_vent"] == "yes":
        assert zone.ventilation_mass_flow.max() == pytest.approx(1400.0 * 1.2 / 3600.0)
        assert (zone.ventilation_mass_flow > 0).sum() == 13 * 365
    else:
        assert zone.ventilation_mass_flow.max() == 0.0
    steps = json.loads((project_path.parent / "equivalence_steps.json").read_text(encoding="utf-8"))
    assert steps["facade"]["window_to_wall_ratio"] == pytest.approx(sum(windows.values()) / 75.6)
    dynamic = project.configuration["dynamic"]
    if case["control"] == "free_float":
        assert (dynamic["plants"], dynamic["heating_max_power"], dynamic["cooling_max_power"]) == (False, 0.0, 0.0)
    else:
        assert dynamic["plants"] and dynamic["heating_max_power"] == 1e6 and dynamic["cooling_max_power"] == -1e6
        templates = district.system_templates
        assert templates["heating_systems"]["bestest_ideal"]["convective_fraction"] == 1.0
        assert templates["cooling_systems"]["bestest_ideal"]["convective_fraction"] == 1.0
