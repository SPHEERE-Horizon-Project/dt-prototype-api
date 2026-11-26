"""WP17b: heat capacity C_m of the 5R1C network (ISO 13790 Eq. 65 and 66 with ISO 13786 kappa).

Owner's decision of 15 November 2026: kappa_j without surface resistances (ISO 13790 clause
G.7; ISO 13786 clause 6, boundary layers modelled separately) and every surface read from its
own room face, so a slab inside a multi-storey zone counts its floor face (IntFloor) and its
ceiling face (IntCeiling) once each (ISO 13786 Annex A). Evidence:
reports/wp17b_5r1c_capacity_20261115/.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from dt_prototype.common import wall_dynamics as wd
from dt_prototype.common.preprocessing.archetypes import ConstructionSpec, Layer
import dt_prototype.Dynamic_RC.simulation.models.model_5r1c as dynamic_model
import dt_prototype.Dynamic_RC.simulation.wall_params as dynamic_wp
import dt_prototype.Monthly_SS.simulation.models.model_5r1c as monthly_model
import dt_prototype.Monthly_SS.simulation.wall_params as monthly_wp

ROOT = Path(__file__).resolve().parents[1]
WP17A = ROOT / "reports" / "wp17a_5r1c_capacity_20261115"
BESTEST = ROOT / "data" / "bestest"
CONCRETE = Layer(thickness=0.200, conductivity=1.80, density=2400.0, specific_heat=1000.0)
EXAMPLE_2 = [Layer(0.005, 1.00, 1200.0, 1500.0), Layer(0.100, 0.04, 30.0, 1400.0), CONCRETE]


def construction(layers, construction_type="ExtWall"):
    return ConstructionSpec(name="test", construction_type=construction_type, layers=list(layers))


@pytest.fixture(scope="module")
def example():
    """Five example buildings (configs/example.json): both 5R1C models for every zone."""
    from dt_prototype.common.project import ProjectInputs
    import dt_prototype.Dynamic_RC.simulation.runner  # noqa: F401  (registers the networks)
    from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig as DynamicConfig
    from dt_prototype.Dynamic_RC.simulation.model_base import get_model_class
    from dt_prototype.Monthly_SS.simulation.config import SimulationConfig as MonthlyConfig
    project = ProjectInputs.load(ROOT / "configs" / "example.json")
    district = project.preprocess()
    operating = {k: tuple(v) if k.endswith("_season") else v for k, v in project.configuration["operating"].items()}
    dynamic_config = DynamicConfig(**operating, **dict(project.configuration["dynamic"], model="5R1C"))
    monthly_config = MonthlyConfig(**operating)
    zones = []
    for building in district.buildings:
        for index, zone in enumerate(building.zones):
            zones.append(dict(
                building_id=str(building.geometry.building_id), zone_id=str(zone.geometry.zone_label),
                dynamic=get_model_class("5R1C")(building, district.weather, dynamic_config, zone_index=index),
                monthly=monthly_model.Model5R1C(building, district.weather, monthly_config, zone_index=index)))
    return zones


def test_both_5r1c_models_use_one_capacity_function():
    assert dynamic_wp.iso13790_capacity_kappa is wd.iso13790_capacity_kappa
    assert monthly_wp.iso13790_capacity_kappa is wd.iso13790_capacity_kappa
    assert dynamic_model.iso13790_capacity_kappa is wd.iso13790_capacity_kappa
    assert monthly_model.iso13790_capacity_kappa is wd.iso13790_capacity_kappa


def test_capacity_kappa_is_the_room_face_without_surface_resistances():
    for item in (construction([CONCRETE]), construction(EXAMPLE_2), construction(EXAMPLE_2, "IntCeiling"),
                 construction(EXAMPLE_2, "IntFloor"), construction(EXAMPLE_2, "Roof")):
        assert wd.iso13790_capacity_kappa(item) == wd.iso13786_kappa(item, surface_resistances=False)[0]
        # the component definition of ISO 13786 (films included) stays the default of iso13786_kappa
        assert wd.iso13786_kappa(item) == wd.iso13786_kappa(item, surface_resistances=True)
        assert wd.iso13786_kappa(item)[0] < wd.iso13790_capacity_kappa(item)


def test_iso13786_annex_d_example_1_without_surface_resistances():
    item = construction([CONCRETE])
    assert tuple(k / 1e3 for k in wd.iso13786_kappa(item, surface_resistances=False)) == pytest.approx((224, 224), abs=0.5)
    assert wd.iso13790_capacity_kappa(item) / 1e3 == pytest.approx(224, abs=0.5)
    assert tuple(k / 1e3 for k in wd.iso13786_kappa(item)) == pytest.approx((86, 171), abs=0.5)


def test_capacity_of_every_zone_is_the_sum_over_room_faces(example):
    for zone in example:
        for model in (zone["dynamic"], zone["monthly"]):
            surfaces = model.zone.surfaces
            kappas = [wd.iso13786_kappa(s.construction, surface_resistances=False)[0] for s in surfaces]
            cm = sum(s.opaque_area * k for s, k in zip(surfaces, kappas))
            am = cm**2 / sum(s.opaque_area * k**2 for s, k in zip(surfaces, kappas))
            assert model.Cm == pytest.approx(cm, rel=1e-12)
            assert model.Am == pytest.approx(am, rel=1e-12)
            assert model.Htr_ms == pytest.approx(9.1 * am, rel=1e-12)


def test_internal_slabs_count_floor_and_ceiling_face_once(example):
    multi = [zone for zone in example if {"IntFloor", "IntCeiling"} <= {s.surface_type for s in zone["monthly"].zone.surfaces}]
    assert multi, "the example buildings have multi-storey zones"
    for zone in multi:
        surfaces = {s.surface_type: s for s in zone["monthly"].zone.surfaces}
        floor, ceiling = surfaces["IntFloor"], surfaces["IntCeiling"]
        assert floor.opaque_area == pytest.approx(ceiling.opaque_area)
        # IntFloor is the flipped IntCeiling stratigraphy: its room face is the floor finish,
        # the far face of the ceiling construction
        assert list(reversed(floor.construction.layers)) == list(ceiling.construction.layers)
        floor_face, ceiling_face = (wd.iso13786_kappa(ceiling.construction, surface_resistances=False)[1],
                                    wd.iso13786_kappa(ceiling.construction, surface_resistances=False)[0])
        assert wd.iso13790_capacity_kappa(floor.construction) == pytest.approx(floor_face, rel=1e-12)
        assert wd.iso13790_capacity_kappa(ceiling.construction) == pytest.approx(ceiling_face, rel=1e-12)
        assert floor_face != pytest.approx(ceiling_face, rel=1e-3)  # the two faces differ in the examples


def test_dynamic_and_monthly_5r1c_carry_the_same_capacity(example):
    for zone in example:
        assert zone["dynamic"].Cm == pytest.approx(zone["monthly"].Cm, rel=1e-12)
        assert zone["dynamic"].Am == pytest.approx(zone["monthly"].Am, rel=1e-12)


def test_default_reproduces_option_C0nf_of_the_wp17a_sensitivity(example):
    """The owner chose C0nf (no films, both slab faces); the default reproduces its zone capacities."""
    recorded = pd.read_csv(WP17A / "capacities.csv", dtype={"building_id": str, "zone_id": str})
    recorded = recorded[(recorded.source == "example") & (recorded.variant == "C0nf")]
    recorded = recorded.set_index(["building_id", "zone_id"])
    assert len(recorded) == len(example)
    for zone in example:
        row = recorded.loc[(zone["building_id"], zone["zone_id"])]
        assert zone["monthly"].Cm / 1e6 == pytest.approx(row.Cm_MJ_K, rel=1e-9)
        assert zone["monthly"].Am == pytest.approx(row.Am_m2, rel=1e-9)


def test_bestest_900_wall_capacity_without_films():
    from scripts.bestest.build_cases import _library_layers, construction_layers, load_cases, load_spec
    spec, case = load_spec(), load_cases()["900"]
    layers, _ = construction_layers(spec["mass_series"][case["mass"]]["wall"], "ExtWall", case, spec, "S1")
    wall = construction([Layer(**layer) for layer in _library_layers(layers)])
    recorded = pd.read_csv(WP17A / "construction_kappas.csv")
    row = recorded[(recorded.source == "BESTEST 900") & (recorded.type == "ExtWall")].iloc[0]
    assert wd.iso13790_capacity_kappa(wall) / 1e3 == pytest.approx(row.iso_24h_no_films, rel=1e-9)  # 108.4
    assert wd.iso13786_kappa(wall)[0] / 1e3 == pytest.approx(row.iso_24h_films, rel=1e-9)  # 61.8, before WP17b


def test_bestest_record_changed_only_in_the_5r1c_rows():
    keys = ["case_id", "input_set", "model", "steps_per_hour", "output"]
    old = pd.read_csv(BESTEST / "expected_results_v0.6.0.csv", dtype={"case_id": str})
    new = pd.read_csv(BESTEST / "expected_results.csv", dtype={"case_id": str})
    merged = old.merge(new, on=keys + ["unit"], suffixes=("_old", "_new"), validate="one_to_one")
    assert len(merged) == len(old) == len(new)
    seven = merged[merged.model == "7R2C"]
    assert (seven.value_old == seven.value_new).all() and (seven.status_old == seven.status_new).all()
    hourly = merged[(merged.model == "5R1C") & (merged.input_set == "S1") & (merged.steps_per_hour == 1)]
    high = hourly[hourly.case_id.str.startswith("9")]
    assert (high.status_old == "outside").sum() == 6 and (high.status_new == "outside").sum() == 0
    assert not (merged[merged.model == "5R1C"].status_new == "outside").any()
