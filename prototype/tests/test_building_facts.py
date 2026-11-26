"""WP1: building facts (reference areas, U-values, envelope conductance)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from dt_prototype.common.building_facts import (
    FACT_COLUMNS, NetFloorCoefficient, building_facts, declared_net_floor_coefficients, main, project_facts,
)
from dt_prototype.common.preprocessing.archetypes import ConstructionSpec, EnvelopeArchetype, WindowSpec
from dt_prototype.common.preprocessing.archetypes import load_envelope_archetypes
from dt_prototype.common.preprocessing.building_input import BuildingInput, ZoneInput, assemble_building_input
from dt_prototype.common.preprocessing.geometry import load_district_geojson, simple_building_geometry
from dt_prototype.common.preprocessing.schedules import load_end_use_schedules
from dt_prototype.common.preprocessing.tabular_geometry import load_district_tables, write_district_tables
from dt_prototype.common.project import ProjectInputs

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "examples"


def _envelope(wwr=0.2):
    constructions = {
        kind: ConstructionSpec.from_u_value(f"t_{kind}", u, "Medium", kind)
        for kind, u in [("ExtWall", 0.3), ("Roof", 0.25), ("GroundFloor", 0.5),
                        ("IntWall", 2.0), ("IntCeiling", 1.5), ("IntFloor", 1.5)]
    }
    return EnvelopeArchetype("test", constructions, WindowSpec(u_value=1.4, shgc=0.6), wwr=wwr)


def _rectangle(coeff=0.8, wwr=0.2):
    # 20 m x 10 m footprint (aspect ratio 2), 6 m high, two floors.
    geometry = simple_building_geometry("R", 200.0, 6.0, 2, "residential", "test", aspect_ratio=2.0,
                                        net_floor_coeff=coeff)
    building = BuildingInput(geometry, zones=[ZoneInput(geometry.zones[0], _envelope(wwr), None)])
    return SimpleNamespace(buildings=[building])


def _value(facts, fact_id, building_id="R", zone_id=""):
    row = facts[(facts.building_id == building_id) & (facts.zone_id == zone_id) & (facts.fact_id == fact_id)]
    assert len(row) == 1, fact_id
    return float(row.value.iloc[0])


def test_hand_calculated_rectangle():
    facts = building_facts(_rectangle(), {"R": NetFloorCoefficient(0.8, "declared")})
    assert tuple(facts.columns) == FACT_COLUMNS
    assert _value(facts, "gross_floor_area_m2") == pytest.approx(400.0, rel=1e-12)
    assert _value(facts, "net_floor_coeff") == 0.8
    assert _value(facts, "net_conditioned_area_m2") == pytest.approx(320.0, rel=1e-12)
    # Perimeter 60 m x 6 m = 360 m2 of wall; 20 % glazed.
    assert _value(facts, "area_wall_m2") == pytest.approx(288.0, rel=1e-12)
    assert _value(facts, "area_window_m2") == pytest.approx(72.0, rel=1e-12)
    assert _value(facts, "area_roof_m2") == pytest.approx(200.0, rel=1e-12)
    assert _value(facts, "area_floor_m2") == pytest.approx(200.0, rel=1e-12)
    assert _value(facts, "u_mean_wall_W_m2K") == pytest.approx(0.3, rel=1e-12)
    assert _value(facts, "u_max_roof_W_m2K") == pytest.approx(0.25, rel=1e-12)
    # Ground floor carries the solvers' 0.7 ground-contact factor.
    assert _value(facts, "u_mean_floor_W_m2K") == pytest.approx(0.35, rel=1e-12)
    assert _value(facts, "u_mean_window_W_m2K") == pytest.approx(1.4, rel=1e-12)
    assert _value(facts, "u_max_window_W_m2K") == 1.4
    # 288*0.3 + 200*0.25 + 200*0.35 + 72*1.4
    assert _value(facts, "ua_envelope_W_K") == pytest.approx(307.2, rel=1e-12)
    zone = facts[facts.zone_id == "single"]
    assert set(zone.fact_id) >= {"net_conditioned_area_m2", "ua_envelope_W_K"}
    assert not {"gross_floor_area_m2", "net_floor_coeff"} & set(zone.fact_id)
    assert _value(facts, "ua_envelope_W_K", zone_id="single") == pytest.approx(307.2, rel=1e-12)


def test_net_equals_gross_times_coefficient_or_fails():
    facts = building_facts(_rectangle(0.8), {"R": NetFloorCoefficient(0.8, "declared")})
    gross, coeff, net = (_value(facts, key) for key in
                         ("gross_floor_area_m2", "net_floor_coeff", "net_conditioned_area_m2"))
    assert net == pytest.approx(gross * coeff, rel=1e-12)
    with pytest.raises(ValueError, match="differs from gross"):
        building_facts(_rectangle(0.8), {"R": NetFloorCoefficient(0.9, "declared")})
    with pytest.raises(ValueError, match="no declared net floor coefficient"):
        building_facts(_rectangle(0.8), {"other": NetFloorCoefficient(0.8, "declared")})


@pytest.mark.parametrize("value", [0.0, -0.1, 1.2, float("nan"), float("inf")])
def test_coefficient_outside_unit_interval_is_an_error(value):
    with pytest.raises(ValueError, match=r"not in \(0, 1\]"):
        building_facts(_rectangle(0.8), {"R": NetFloorCoefficient(value, "declared")})


def test_derived_coefficient_above_one_is_an_error():
    district = _rectangle(1.0)
    district.buildings[0].zones[0].geometry.net_floor_area = 450.0
    with pytest.raises(ValueError, match=r"not in \(0, 1\]"):
        building_facts(district)
    district.buildings[0].zones[0].geometry.net_floor_area = 360.0
    facts = building_facts(district)
    assert _value(facts, "net_floor_coeff") == pytest.approx(0.9, rel=1e-12)
    assert facts.loc[facts.fact_id == "net_floor_coeff", "source"].iloc[0].startswith("derived")


def test_adiabatic_surfaces_are_excluded_from_conductance_and_statistics():
    district = _rectangle()
    surfaces = district.buildings[0].zones[0].geometry.surfaces
    roof = next(s for s in surfaces if s.surface_type == "Roof")
    long_wall = next(s for s in surfaces if s.surface_type == "ExtWall")
    assert long_wall.area == pytest.approx(120.0, rel=1e-12)
    roof.boundary_condition = "adiabatic"
    long_wall.boundary_condition = "adiabatic"
    facts = building_facts(district, {"R": NetFloorCoefficient(0.8, "declared")})
    assert _value(facts, "area_roof_m2") == 0.0
    assert not facts.fact_id.isin(["u_mean_roof_W_m2K", "u_max_roof_W_m2K"]).any()
    assert _value(facts, "area_wall_m2") == pytest.approx(192.0, rel=1e-12)
    assert _value(facts, "area_window_m2") == pytest.approx(48.0, rel=1e-12)
    # 307.2 - roof 50 - wall 96*0.3 - window 24*1.4
    assert _value(facts, "ua_envelope_W_K") == pytest.approx(307.2 - 50.0 - 28.8 - 33.6, rel=1e-12)
    # Areas of the physical surfaces are unchanged.
    assert roof.area == 200.0


def test_no_glazing_gives_zero_window_area_and_no_window_u_rows():
    facts = building_facts(_rectangle(wwr=0.0), {"R": NetFloorCoefficient(0.8, "declared")})
    assert _value(facts, "area_window_m2") == 0.0
    assert not facts.fact_id.str.contains("_window_W_m2K").any()


def _assemble(geometries):
    archetypes = load_envelope_archetypes(DATA / "archetypes.json")
    schedules = load_end_use_schedules(DATA / "schedules.json", year=2023, time_steps_per_hour=1)
    return SimpleNamespace(buildings=[assemble_building_input(g, archetypes, schedules) for g in geometries])


def _comparable(facts):
    return facts.drop(columns="source").reset_index(drop=True)


def test_geojson_and_tabular_examples_give_identical_facts():
    geojson = project_facts(ProjectInputs.load(ROOT / "configs" / "example.json"))
    tabular = project_facts(ProjectInputs.load(ROOT / "configs" / "example_tabular.json"))
    pd.testing.assert_frame_equal(_comparable(geojson), _comparable(tabular), check_exact=True)
    differing = geojson.source != tabular.source
    assert set(geojson.loc[differing, "fact_id"]) == {"net_floor_coeff"}
    assert geojson.building_id.nunique() == 5
    assert set(geojson.zone_id) >= {"", "upper", "lower"}


def test_route_parity_with_a_declared_coefficient(tmp_path):
    data = json.loads((DATA / "example_district.geojson").read_text(encoding="utf-8"))
    for feature in data["features"]:
        feature["properties"]["NetFloorCoeff"] = 0.85
    geojson_path = tmp_path / "district.geojson"
    geojson_path.write_text(json.dumps(data), encoding="utf-8")
    write_district_tables(load_district_geojson(geojson_path), tmp_path / "tables")
    declared = declared_net_floor_coefficients(geojson_path)
    assert {c.value for c in declared.values()} == {0.85}
    from_geojson = building_facts(_assemble(load_district_geojson(geojson_path)), declared)
    from_tables = building_facts(_assemble(load_district_tables(tmp_path / "tables")))
    coefficient = from_geojson.fact_id == "net_floor_coeff"
    pd.testing.assert_frame_equal(_comparable(from_geojson[~coefficient]), _comparable(from_tables[~coefficient]),
                                  check_exact=True)
    pd.testing.assert_series_equal(from_geojson.loc[coefficient, "value"].reset_index(drop=True),
                                   from_tables.loc[coefficient, "value"].reset_index(drop=True), rtol=1e-12)
    assert (from_tables.loc[coefficient, "source"].str.startswith("derived")).all()
    assert (from_geojson.loc[coefficient, "source"] == "geojson NetFloorCoeff").all()


def test_absent_geojson_coefficient_is_labelled():
    declared = declared_net_floor_coefficients(DATA / "example_district.geojson")
    assert set(declared) == {"1", "18", "19", "20", "21"}
    assert all(c.value == 1.0 and "absent" in c.source for c in declared.values())


def test_zone_rows_add_up_to_building_rows():
    facts = project_facts(ProjectInputs.load(ROOT / "configs" / "example.json"))
    additive = ["net_conditioned_area_m2", "area_wall_m2", "area_roof_m2", "area_floor_m2",
                "area_window_m2", "ua_envelope_W_K"]
    for building_id, rows in facts.groupby("building_id"):
        zones = rows[rows.zone_id != ""]
        for fact in additive:
            total = rows[(rows.zone_id == "") & (rows.fact_id == fact)].value.iloc[0]
            assert zones[zones.fact_id == fact].value.sum() == pytest.approx(total, rel=1e-12), (building_id, fact)


def test_conductance_equals_the_5r1c_transmission_conductance():
    from dt_prototype.Monthly_SS.simulation.config import SimulationConfig
    from dt_prototype.Monthly_SS.simulation.models.model_5r1c import Model5R1C

    project = ProjectInputs.load(ROOT / "configs" / "example.json")
    district = project.preprocess()
    facts = building_facts(district, declared_net_floor_coefficients(project.paths["geometry"]))
    operating = dict(project.configuration["operating"])
    for key in ("heating_season", "cooling_season"):
        operating[key] = tuple(operating[key])
    config = SimulationConfig(**operating)
    for building in district.buildings:
        building_id = str(building.geometry.building_id)
        total = 0.0
        for index, zone in enumerate(building.zones):
            model = Model5R1C(building, district.weather, config, zone_index=index)
            total += model.UA_tot
            assert _value(facts, "ua_envelope_W_K", building_id, zone.geometry.zone_label) == pytest.approx(
                model.UA_tot, rel=1e-12)
        assert _value(facts, "ua_envelope_W_K", building_id) == pytest.approx(total, rel=1e-12)


def test_command_writes_facts_and_manifest(tmp_path, capsys):
    out = tmp_path / "facts"
    main(["--config", str(ROOT / "configs" / "example_tabular.json"), "--output", str(out)])
    capsys.readouterr()
    facts = pd.read_csv(out / "building_facts.csv", dtype={"building_id": str, "zone_id": str},
                        keep_default_na=False)
    assert list(facts.columns) == list(FACT_COLUMNS)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete"
    assert manifest["geometry_format"] == "tabular"
    assert set(manifest["input_hashes"]) == {"configuration", "geometry", "weather_epw", "envelopes",
                                             "schedules", "systems"}
    assert manifest["rows"] == len(facts)
    import hashlib
    assert manifest["outputs"]["building_facts.csv"] == hashlib.sha256(
        (out / "building_facts.csv").read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        main(["--config", str(ROOT / "configs" / "example_tabular.json"), "--output", str(out)])


def test_written_values_round_trip_exactly(tmp_path, capsys):
    out = tmp_path / "facts"
    main(["--config", str(ROOT / "configs" / "example.json"), "--output", str(out)])
    capsys.readouterr()
    written = pd.read_csv(out / "building_facts.csv", dtype={"building_id": str, "zone_id": str},
                          keep_default_na=False, float_precision="round_trip")
    direct = project_facts(ProjectInputs.load(ROOT / "configs" / "example.json"))
    pd.testing.assert_frame_equal(written, direct.reset_index(drop=True), check_exact=True)
