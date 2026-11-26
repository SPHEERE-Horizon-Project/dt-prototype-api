"""Physics corrections of 12 November 2026 (docs/review_20261112.md).

Independent oracles, deliberately written in each standard's own convention:

- ISO 13786: ``Z = Z_s2 Z_N ... Z_1 Z_s1``, side 1 internal, layers inside -> outside,
  ``kappa_1 = T/(2 pi) |(Z11 - 1)/Z12|``;
- VDI 6007-1 / TEASER: the real 4x4 chain-matrix form of VDI 6007-1 eq. (2), layers
  multiplied room layer first, ``r1``/``c1``/``c1_korr`` as in TEASER
  ``Wall.calc_equivalent_res``.

They share no code with ``dt_prototype.common.wall_dynamics``.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from tests.Dynamic_RC.conftest import make_box_building
from dt_prototype.common import wall_dynamics as wd
from dt_prototype.common.preprocessing.archetypes import ConstructionSpec, Layer
from dt_prototype.common.solar_collector import collector_heat
from dt_prototype.Dynamic_RC.simulation import wall_params as dyn_wp
from dt_prototype.Dynamic_RC.simulation.models.model_5r1c import Model5R1C as DynamicModel5R1C
from dt_prototype.Dynamic_RC.simulation.pv_system import Battery
from dt_prototype.Monthly_SS.simulation import wall_params as monthly_wp
from dt_prototype.Monthly_SS.simulation.config import SimulationConfig as MonthlyConfig
from dt_prototype.Monthly_SS.simulation.models.model_5r1c import Model5R1C as MonthlyModel5R1C

PLASTER = Layer(0.015, 0.7, 1400.0, 1000.0)
RENDER = Layer(0.01, 0.9, 1800.0, 1000.0)
CONCRETE = Layer(0.20, 2.0, 2400.0, 1000.0)
MASONRY = Layer(0.30, 0.8, 1600.0, 1000.0)
EPS = Layer(0.10, 0.035, 30.0, 1400.0)
EPS_THIN = Layer(0.06, 0.035, 30.0, 1400.0)

# layer lists INSIDE -> OUTSIDE (room first); ConstructionSpec stores the reverse
WALLS_ROOM_FIRST = {
    "external_insulation": [PLASTER, CONCRETE, EPS, RENDER],
    "internal_insulation": [PLASTER, EPS_THIN, MASONRY, RENDER],
}


def stored(name, layers_room_first, ctype="ExtWall"):
    return ConstructionSpec(name, ctype, list(reversed(layers_room_first)))


# --------------------------------------------------------------------------- #
# Independent oracles
# --------------------------------------------------------------------------- #
def iso13786_oracle(layers_room_first, r_si, r_se, period=86400.0):
    z = np.array([[1, -r_si], [0, 1]], complex)
    for layer in layers_room_first:
        delta = math.sqrt(layer.conductivity * period / (math.pi * layer.density * layer.specific_heat))
        xi = layer.thickness / delta
        ch, sh, c, s = math.cosh(xi), math.sinh(xi), math.cos(xi), math.sin(xi)
        z11 = ch * c + 1j * sh * s
        z12 = -delta / (2 * layer.conductivity) * (sh * c + ch * s + 1j * (ch * s - sh * c))
        z21 = -layer.conductivity / delta * (sh * c - ch * s + 1j * (sh * c + ch * s))
        z = np.array([[z11, z12], [z21, z11]]) @ z
    z = np.array([[1, -r_se], [0, 1]], complex) @ z
    return (period / (2 * math.pi) * abs((z[0, 0] - 1) / z[0, 1]),
            period / (2 * math.pi) * abs((z[1, 1] - 1) / z[0, 1]))


def teaser_oracle(layers_room_first, area, t_bt, outer):
    omega = 2 * np.pi / (86400 * t_bt)
    r = np.array([l.thickness / l.conductivity for l in layers_room_first])
    c = np.array([l.density * l.specific_heat * l.thickness for l in layers_room_first])
    x = np.sqrt(0.5 * omega * r * c)
    ch, sh, co, si = np.cosh(x), np.sinh(x), np.cos(x), np.sin(x)
    re11, im11 = ch * co, sh * si
    re12 = r * np.sqrt(1 / (2 * omega * r * c)) * (ch * si + sh * co)
    im12 = r * np.sqrt(1 / (2 * omega * r * c)) * (ch * si - sh * co)
    re21, im21 = (-1 / r) * x * (ch * si - sh * co), (1 / r) * x * (ch * si + sh * co)
    m = np.eye(4)
    for i in range(len(r)):  # VDI 6007-1 eq. (2) real form, room layer first
        m = m @ np.array([[re11[i], im11[i], re12[i], im12[i]], [-im11[i], re11[i], -im12[i], re12[i]],
                          [re21[i], im21[i], re11[i], im11[i]], [-im21[i], re21[i], -im11[i], re11[i]]])
    r1 = (1 / area) * ((m[3][3] - 1) * m[0][2] + m[2][3] * m[0][3]) / ((m[3][3] - 1) ** 2 + m[2][3] ** 2)
    if not outer:
        return r1, area * ((m[3][3] - 1) ** 2 + m[2][3] ** 2) / (omega * (m[0][2] * m[2][3] - (m[3][3] - 1) * m[0][3]))
    return r1, (1 / (omega * r1)) * ((r.sum() - m[0][2] * m[3][3] - m[0][3] * m[2][3])
                                     / (m[3][3] * m[0][3] - m[0][2] * m[2][3]))


def retained_period_rule(r2, c2, r7, c7):
    rr, cr = r2 / r7, c2 / c7
    return 2 if (rr > 0.99 and cr < 0.95) or ((rr < 0.95 and cr < 0.95) and abs(rr - cr) > 0.3) else 7


CONSTRUCTIONS = {
    **{name: stored(name, layers) for name, layers in WALLS_ROOM_FIRST.items()},
    "single_layer_extwall": ConstructionSpec.from_u_value("w", 0.5, "Heavy", "ExtWall"),
    "single_layer_roof": ConstructionSpec.from_u_value("r", 0.3, "Medium", "Roof"),
    "single_layer_groundfloor": ConstructionSpec.from_u_value("g", 0.8, "Very heavy", "GroundFloor"),
    "partition": ConstructionSpec.from_u_value("p", 2.0, "Medium", "IntWall"),
    "asymmetric_ceiling": ConstructionSpec("c", "IntCeiling", [Layer(0.015, 1.47, 1700, 1000),
                                                                Layer(0.06, 0.18, 710, 1000),
                                                                Layer(0.02, 0.7, 1400, 1000)]),
}


# --------------------------------------------------------------------------- #
# Shared implementation, ISO 13786 and VDI 6007
# --------------------------------------------------------------------------- #
def test_single_shared_implementation_is_reexported():
    assert dyn_wp.iso13790_kappa is wd.iso13786_kappa
    assert monthly_wp.iso13790_kappa is wd.iso13786_kappa
    assert dyn_wp.vdi6007_surface_params is wd.vdi6007_surface_params


@pytest.mark.parametrize("name", sorted(CONSTRUCTIONS))
def test_iso13786_kappa_matches_independent_standard_form(name):
    con = CONSTRUCTIONS[name]
    expected = iso13786_oracle(wd.room_first(con), con.r_si, con.r_se)
    np.testing.assert_allclose(wd.iso13786_kappa(con), expected, rtol=1e-10)


def test_room_face_sees_internal_film():
    """A homogeneous layer: the face behind the larger film has the smaller kappa."""
    wall = ConstructionSpec.from_u_value("w", 0.5, "Heavy", "ExtWall")  # R_si 0.13 > R_se 0.04
    k_int, k_ext = wd.iso13786_kappa(wall)
    assert k_int < k_ext
    partition = ConstructionSpec.from_u_value("p", 2.0, "Medium", "IntWall")  # equal films
    k_int, k_ext = wd.iso13786_kappa(partition)
    assert k_int == pytest.approx(k_ext, rel=1e-12)


def test_iso13786_regression_values():
    """Fixed values for an externally insulated concrete wall (24 h, films included)."""
    k_int, k_ext = wd.iso13786_kappa(CONSTRUCTIONS["external_insulation"])
    assert k_int == pytest.approx(76118.6984977907, rel=1e-9)
    assert k_ext == pytest.approx(20309.570520311663, rel=1e-9)  # 10 mm render seen through R_se


@pytest.mark.parametrize("name", sorted(CONSTRUCTIONS))
@pytest.mark.parametrize("asim", [True, False])
def test_vdi6007_room_side_matches_teaser_with_retained_period_rule(name, asim):
    con, area = CONSTRUCTIONS[name], 12.5
    two = teaser_oracle(wd.room_first(con), area, 2, asim)
    seven = teaser_oracle(wd.room_first(con), area, 7, asim)
    days = retained_period_rule(*two, *seven)
    expected = two if days == 2 else seven
    np.testing.assert_allclose(wd.vdi6007_surface_params(con, area, asim), expected, rtol=1e-9)


def test_vdi6007_regression_values_external_insulation():
    """TEASER room-side values (7 d) for the externally insulated wall."""
    r1, c1 = wd.vdi6007_surface_params(CONSTRUCTIONS["external_insulation"], 1.0, asim=True)
    assert r1 == pytest.approx(0.05055058635452547, rel=1e-9)
    assert c1 == pytest.approx(496743.30703104584, rel=1e-9)


def test_orientation_is_consistent_between_iso_and_vdi():
    """Mass facing the room gives the larger room-side capacity in BOTH methods."""
    mass_inside, mass_outside = CONSTRUCTIONS["external_insulation"], CONSTRUCTIONS["internal_insulation"]
    assert wd.iso13786_kappa(mass_inside)[0] > 3 * wd.iso13786_kappa(mass_outside)[0]
    assert wd.vdi6007_surface_params(mass_inside, 1.0, True)[1] > 3 * wd.vdi6007_surface_params(mass_outside, 1.0, True)[1]
    # the room-side resistance in front of the mass is small only when the mass faces the room
    assert wd.vdi6007_surface_params(mass_inside, 1.0, True)[0] < 0.1 < wd.vdi6007_surface_params(mass_outside, 1.0, True)[0]


def test_far_face_option_reverses_the_stack():
    con = CONSTRUCTIONS["external_insulation"]
    mirrored = ConstructionSpec("m", "ExtWall", list(reversed(con.layers)))
    np.testing.assert_allclose(wd.vdi6007_surface_params(con, 2.0, False, face="far"),
                               wd.vdi6007_surface_params(mirrored, 2.0, False), rtol=1e-12)


def test_vdi_chain_matrix_is_inverse_of_iso13786_matrix():
    layers = WALLS_ROOM_FIRST["external_insulation"]
    a = wd.chain_matrix(layers, 86400.0)
    z = np.eye(2, dtype=complex)
    for layer in layers:
        delta = math.sqrt(layer.conductivity * 86400.0 / (math.pi * layer.density * layer.specific_heat))
        xi = layer.thickness / delta
        ch, sh, c, s = math.cosh(xi), math.sinh(xi), math.cos(xi), math.sin(xi)
        z = np.array([[ch * c + 1j * sh * s, -delta / (2 * layer.conductivity) * (sh * c + ch * s + 1j * (ch * s - sh * c))],
                      [-layer.conductivity / delta * (sh * c - ch * s + 1j * (sh * c + ch * s)), ch * c + 1j * sh * s]]) @ z
    np.testing.assert_allclose(a @ z, np.eye(2), atol=1e-10)
    assert abs(np.linalg.det(a) - 1) < 1e-10


def test_chain_matrix_limits():
    """Thin layer: kappa -> C/2 per face without films; massless layer -> pure resistance."""
    thin = Layer(1e-4, 1.0, 2000.0, 1000.0)
    a = wd.chain_matrix([thin], 86400.0)
    kappa = 1 / ((2 * math.pi / 86400.0) * abs(wd.storage_impedance(a)))
    assert kappa == pytest.approx(thin.areal_heat_capacity / 2, rel=1e-6)
    massless = Layer(0.1, 0.05, 0.0, 1000.0)
    np.testing.assert_allclose(wd.layer_matrix(massless, 1e-4), [[1, 2.0], [0, 1]])


# --------------------------------------------------------------------------- #
# Opaque solar gains use the air-to-air U_c (ISO 13790 11.3.4)
# --------------------------------------------------------------------------- #
def test_opaque_solar_gain_equals_steady_conduction_split(weather):
    building = make_box_building(n_steps=weather.n_steps)
    building.zones[0].envelope.wwr = 0.0  # opaque envelope only
    monthly = MonthlyModel5R1C(building, weather, MonthlyConfig())
    expected = np.zeros(weather.n_steps)
    for s in monthly.zone.surfaces:
        if not s.is_external or s.surface_type not in ("ExtWall", "Roof"):
            continue
        c = s.construction
        # share of a flux absorbed at the outer surface conducted to the room air
        inward = c.r_se / (c.r_se + c.net_resistance + c.r_si)
        expected += s.opaque_area * inward * (c.solar_absorptance * s.poa_global
                                              - s.sky_view_factor * monthly.zone.h_r_ext * weather.average_dt_air_sky)
    np.testing.assert_allclose(monthly.phi_sol, expected, rtol=1e-12, atol=1e-9)
    from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig
    dynamic = DynamicModel5R1C(building, weather, SimulationConfig(model="5R1C", latent=False))
    np.testing.assert_allclose(dynamic.phi_sol, monthly.phi_sol, rtol=1e-12)


# --------------------------------------------------------------------------- #
# 5R1C operative temperature (ISO 13790 Annex C, C.11)
# --------------------------------------------------------------------------- #
def test_5r1c_operative_temperature_iso_weights():
    m = object.__new__(DynamicModel5R1C)
    m.Htr_is, m.Htr_w, m.Htr_ms, m.Htr_em, m.Cm = 1500.0, 120.0, 2800.0, 260.0, 6.0e7
    m.phi_ia, m.phi_st, m.phi_m = np.array([500.0]), np.array([800.0]), np.array([600.0])
    m.zone = SimpleNamespace(air_thermal_capacity=4.0e5)
    m.tau, m._t_ext, m._t_sup, m.Ta0, m.Tm0 = 3600.0, np.array([-2.0]), -2.0, 19.0, np.array([18.0, 18.0])
    phi, rad, conv, h_vent, h_inf, te = 900.0, 0.3, 0.7, 40.0, 20.0, -2.0
    _, t_air, t_op, t_mr, _ = m.sensible_balance("phiset", 0, (h_vent, h_inf), (rad, conv), phi_hc_set=phi)
    # independent solution of the ISO 13790 air / central / mass nodes (implicit Euler)
    y = np.array([[-(1500.0 + h_inf + h_vent) - 4.0e5 / 3600.0, 1500.0, 0.0],
                  [1500.0, -(1500.0 + 120.0 + 2800.0), 2800.0],
                  [0.0, 2800.0, -6.0e7 / 3600.0 - 260.0 - 2800.0]])
    q = np.array([-phi * conv - h_inf * te - h_vent * te - 500.0 - 4.0e5 * 19.0 / 3600.0,
                  -phi * rad - 800.0 - 120.0 * te,
                  -260.0 * te - 600.0 - 6.0e7 * 18.0 / 3600.0])
    air, t_s, _ = np.linalg.solve(y, q)
    assert t_air == pytest.approx(air)
    assert t_op == pytest.approx(0.3 * air + 0.7 * t_s)          # ISO 13790 (C.11)
    assert t_mr == pytest.approx(1.4 * t_s - 0.4 * air)           # theta_op = (air + mr)/2


# --------------------------------------------------------------------------- #
# Battery dispatch: exact meter balances
# --------------------------------------------------------------------------- #
def _daily_profiles(days=7):
    t = np.arange(24 * days)
    pv = np.clip(np.sin((t % 24 - 6) / 12 * np.pi), 0, None) * 4000.0
    load = 800 + 400 * np.cos(t / 24 * 2 * np.pi)
    return pv, load


def test_battery_balances_close_every_step():
    pv, load = _daily_profiles()
    battery = Battery()
    f = battery.dispatch(pv, load, 1.0)
    np.testing.assert_allclose(f["direct_solar"] + f["to_battery"] + f["to_grid"], pv, atol=1e-9)
    np.testing.assert_allclose(f["direct_solar"] + f["from_battery"] + f["from_grid"], load, atol=1e-9)
    assert (f["to_grid"] >= -1e-12).all() and (f["from_grid"] >= -1e-12).all()
    assert (f["soc"] >= battery.min_charge - 1e-12).all() and (f["soc"] <= battery.max_charge + 1e-12).all()
    # storage energy balance: SOC change = stored - drawn
    stored = f["to_battery"] * battery.charge_efficiency
    drawn = f["from_battery"] / battery.discharge_efficiency
    soc_wh = f["soc"] * battery.capacity_wh
    np.testing.assert_allclose(np.diff(soc_wh), (stored - drawn)[1:], atol=1e-6)
    np.testing.assert_allclose(f["losses"], f["to_battery"] - stored + drawn - f["from_battery"], atol=1e-9)


def test_battery_without_surplus_imports_exactly_the_deficit():
    pv, load = np.zeros(48), np.full(48, 1000.0)
    battery = Battery()
    battery.capacity_wh = 10000.0
    battery.initial_charge = battery.min_charge  # empty usable window
    f = battery.dispatch(pv, load, 1.0)
    np.testing.assert_allclose(f["from_grid"], load - pv)
    assert f["losses"].sum() == 0.0


# --------------------------------------------------------------------------- #
# Collector output: EN ISO 9806 quasi-steady form shared by both paths
# --------------------------------------------------------------------------- #
def test_collector_heat_bounds_and_form():
    g = np.array([0.0, 50.0, 300.0, 800.0, 1000.0])
    t = np.array([35.0, 35.0, 10.0, 20.0, -5.0])
    q = collector_heat(g, t, area_m2=2.0, eta0=0.8, a1_W_m2K=3.5, a2_W_m2K2=0.015, mean_fluid_temperature_C=50.0)
    lift = np.maximum(50.0 - t, 0)
    np.testing.assert_allclose(q, 2.0 * np.maximum(0.8 * g - 3.5 * lift - 0.015 * lift**2, 0))
    assert q[0] == 0.0
    assert (q <= 2.0 * 0.8 * g + 1e-12).all()  # efficiency never exceeds eta0


def test_native_collector_uses_shared_equation(district):
    from dt_prototype.Dynamic_RC.simulation.solar_thermal import SolarThermalCollector
    from dt_prototype.Dynamic_RC.simulation.zone import build_zone
    building = next(b for b in district.buildings if b.name == "Test building 2")
    zone = build_zone(building, district.weather)
    collector = SolarThermalCollector(zone, district.weather, daily_dhw_kwh=50.0)
    t_ext = district.weather.df["temp_air"].to_numpy()
    expected = sum(collector_heat(r.poa_global, t_ext, area_m2=r.gross_area * collector.coverage_factor,
                                  eta0=0.8, a1_W_m2K=3.5, a2_W_m2K2=0.015, mean_fluid_temperature_C=51.0)
                   for r in zone.surfaces if r.surface_type == "Roof" and r.poa_global is not None)
    np.testing.assert_allclose(collector.production(t_ext), expected, rtol=1e-12)
    roof_g = sum(r.poa_global * r.gross_area * collector.coverage_factor for r in zone.surfaces if r.surface_type == "Roof")
    assert (collector.production(t_ext) <= 0.8 * roof_g + 1e-9).all()
