"""Floor grouping, mass conservation, spatial bounds and calculation-route parity."""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.preparation import load_setup, rectangle_feature
from dt_prototype.common.preprocessing.geometry import building_geometry_from_feature
from dt_prototype.common.preprocessing.tabular_geometry import load_district_tables, write_district_tables
from dt_prototype.common.preprocessing.building_input import preprocess_geometries
from dt_prototype.Energy_carriers.adapters import solve_cases, energy_inputs, zone_allocations
from dt_prototype.Energy_carriers.preprocessing import prepare_common
from dt_prototype.Energy_carriers.config import EnergyConfig
from dt_prototype.Energy_carriers.engine import calculate

ROOT = Path(__file__).resolve().parents[1]


def feature(floors=6, count=3):
    b = deepcopy(load_setup(ROOT / "configs/parametric_example.json")["building"])
    b.update(n_floors=floors, zone_count=count)
    return rectangle_feature(b)


@pytest.mark.parametrize("floors,count", [(1,1),(2,1),(2,2),(3,3),(4,3),(6,1),(6,2),(6,3),(10,3)])
def test_explicit_groups_conserve_extensive_geometry_and_mass(floors, count):
    g = building_geometry_from_feature(feature(floors, count))
    assert len(g.zones) == count
    assert sum(z.n_floors for z in g.zones) == floors
    assert g.net_floor_area == pytest.approx(300 * floors)
    assert g.volume == pytest.approx(900 * floors)
    for kind, expected in [("Roof",300),("GroundFloor",300),("ExtWall",210*floors),
                           ("IntFloor",300*(floors-1)),("IntCeiling",300*(floors-1))]:
        assert sum(s.area for s in g.surfaces if s.surface_type == kind) == pytest.approx(expected)
    bottom = 0
    for z in g.zones:
        heights = [v[2] for s in z.surfaces if s.surface_type == 'ExtWall' for v in s.vertices]
        assert min(heights) == pytest.approx(bottom)
        bottom += z.n_floors * 3
        assert max(heights) == pytest.approx(bottom)
    assert any(s.surface_type == 'Roof' for s in g.zones[-1].surfaces)
    assert any(s.surface_type == 'GroundFloor' for s in g.zones[0].surfaces)


@pytest.mark.parametrize("bad", [0,4,-1,True,3.0,'3'])
def test_invalid_zone_count_is_not_coerced(bad):
    f = feature()
    f['properties']['Zone Count'] = bad
    with pytest.raises(ValueError,match='Zone Count'):
        building_geometry_from_feature(f)


def test_empty_groups_equal_uses_and_legacy_branch():
    with pytest.raises(ValueError,match='exceed'):
        building_geometry_from_feature(feature(2,3))
    f = feature()
    f['properties'].update({'Lower End Use':'residential','Upper End Use':'residential'})
    assert len(building_geometry_from_feature(f).zones) == 3
    del f['properties']['Zone Count']
    assert len(building_geometry_from_feature(f).zones) == 1
    f['properties']['Lower End Use']='services'
    legacy = building_geometry_from_feature(f)
    assert [z.zone_label for z in legacy.zones] == ['upper','lower']
    assert sum(s.area for s in legacy.surfaces if s.surface_type == 'IntFloor') == 300*4


def test_holes_and_rotation_keep_middle_floor_bounds():
    f = feature()
    f['geometry']['coordinates'] = [[[0,0],[30,0],[30,30],[0,30],[0,0]],
                                    [[10,10],[10,20],[20,20],[20,10],[10,10]]]
    g = building_geometry_from_feature(f)
    assert g.footprint_area == 800
    middle = g.zones[1]
    assert len([s for s in middle.surfaces if s.surface_type=='ExtWall']) == 8
    assert {v[2] for s in middle.surfaces if s.surface_type=='ExtWall' for v in s.vertices} == {3,15}


def test_cadastral_generator_preserves_deliberate_three_zone_choice(tmp_path):
    import json
    from dt_prototype.common.preprocessing.cadastre import generate_cadastral_inputs
    f = feature()
    f['properties'].update(use='residential', ground_floor_use='residential')
    source = tmp_path/'source.geojson'
    source.write_text(json.dumps({'type':'FeatureCollection','features':[f]}))
    rules = tmp_path/'rules.json'
    rules.write_text(json.dumps({'schema_version':'1.0','defaults':{'envelope':'1981-1990',
        'end_use':'residential','storey_height_m':3,'n_floors':1},'use_map':{'residential':'residential','services':'services'},'rules':[]}))
    manifest = generate_cadastral_inputs(source,rules,tmp_path/'prepared')
    assert manifest['three_zone_count'] == 1
    g = load_district_tables(tmp_path/'prepared/geometry')[0]
    assert [z.n_floors for z in g.zones] == [1,4,1]


def test_detailed_shading_uses_distinct_three_zone_receiver_heights():
    from types import SimpleNamespace
    from dt_prototype.common.preprocessing.shading import prepare_shading
    receiver = building_geometry_from_feature(feature())
    blocker_feature = feature(2,1)
    blocker_feature['properties'].update(id='obstacle',Name='obstacle',simulation_role='obstacle')
    blocker_feature['geometry']['coordinates'] = [[[-10,20],[30,20],[30,22],[-10,22],[-10,20]]]
    blocker=building_geometry_from_feature(blocker_feature)
    index=pd.date_range('2023-01-01',periods=2,freq='h')
    w=SimpleNamespace(df=pd.DataFrame({'g':100.,'b':80.,'sun_elevation':10.,'sun_azimuth':0.},index=index),
                      n_steps=2,irradiance_columns=lambda az,tilt:('g','b'))
    prepare_shading([receiver,blocker],w,{'mode':'detailed','max_samples_axis':2})
    factors=[next(s for s in z.surfaces if s.surface_type=='ExtWall' and abs(s.azimuth)<1e-8).beam_factors[0]
             for z in receiver.zones]
    assert factors[0] < factors[-1]


@pytest.fixture(scope='module')
def districts(tmp_path_factory):
    folder = tmp_path_factory.mktemp('explicit_geometry')
    geometries = [building_geometry_from_feature(feature(6,count)) for count in (1,2,3)]
    pairs=[]
    for count,g in enumerate(geometries,1):
        write_district_tables([g],folder/str(count))
        tab = load_district_tables(folder/str(count))
        args = [ROOT/'data/examples/ITA_Venezia-Tessera.161050_IGDG.epw',
                ROOT/'data/examples/archetypes.json',ROOT/'data/examples/schedules.json']
        pairs.append((preprocess_geometries([g],*args),preprocess_geometries(tab,*args)))
    return pairs


@pytest.mark.parametrize('count',[1,2,3])
@pytest.mark.parametrize('family,model', [('Dynamic_RC','5R1C'),('Dynamic_RC','7R2C'),
    ('Monthly_SS','5R1C'),('Monthly_SS_simplified','5R1C'),('Monthly_SS_VBDD','5R1C')])
def test_same_method_geojson_tabular_energy_and_zone_parity(districts,tmp_path,count,family,model):
    energy=EnergyConfig.load(ROOT/'configs/energy_example.json')
    frames=[]
    for i,d in enumerate(districts[count-1]):
        b=d.buildings[0]
        common=prepare_common(b,d.weather,energy)
        assert common.metadata['roof_area_m2']==300
        cases=solve_cases(b,d.weather,{'heating_season':[288,120],'cooling_season':[152,273],
            'ahu_mode':'extended','initial_temperature':15.,'initial_specific_humidity':.0105},
            family,tmp_path/str(i),dynamic_options={'model':model,'latent':False,'plants':False,'pv_battery':False},zone_mode='both')
        bundle=[]
        for case in cases:
            result=calculate(energy_inputs(case,common),energy,'1',resolution=case.resolution)
            allocation=zone_allocations(case,common,result)
            assert np.isfinite(case.total().select_dtypes('number')).all().all()
            bundle.append((case.total(),result.monthly(),allocation))
        frames.append(bundle)
    assert len(frames[0])==len(frames[1])
    for expected,actual in zip(*frames):
        for a,b in zip(expected,actual):
            pd.testing.assert_frame_equal(a,b,check_exact=True)
