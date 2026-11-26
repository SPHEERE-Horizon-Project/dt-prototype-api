"""Analytic visibility, energy invariants and public input-route checks."""
import copy
import csv
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.preprocessing.shading import (
    beam_visibility, corrected_irradiance, window_factors, prepare_shading,
    monthly_shading, sample_points, time_hash,
)
from dt_prototype.common.preprocessing.archetypes import WindowSpec
from dt_prototype.common.preprocessing.geometry import building_geometry_from_feature, BuildingGeometry
from dt_prototype.common.preprocessing.building_input import preprocess_district, preprocess_tabular_district, BuildingInput
from dt_prototype.common.preprocessing.tabular_geometry import write_district_tables

DATA = Path(__file__).parents[1]/'data/examples'


def wall(x1, y1, x2, y2, z=10):
    return [[x1,y1,0],[x2,y2,0],[x2,y2,z],[x1,y1,z]]


def test_analytic_low_sun_blocked_high_sun_clear_and_behind_clear():
    # At y=0 the ray height is 1+10*tan(elevation).
    result = beam_visibility(np.array([[0,-10,1.]]), [wall(-1,0,1,0)],
                             np.array([30.,60.,30.]), np.array([0.,0.,180.]))
    np.testing.assert_equal(result, [0,1,1])


def test_partial_visibility_and_no_self_hit():
    points = np.array([[0,-10,1.],[3,-10,1.]])
    assert beam_visibility(points, [wall(-1,0,1,0)], np.array([30.]), np.array([0.]))[0] == .5
    assert beam_visibility(np.array([[0,0,1.]]), [wall(-1,0,1,0)], np.array([30.]), np.array([0.]))[0] == 1


def test_perpendicular_wing_is_an_obstacle_without_orientation_filter():
    # A north-facing receiver may be blocked by a north/south wing to its east.
    result = beam_visibility(np.array([[0.,0.,1.]]), [wall(5,0,5,10)], np.array([30.]), np.array([45.]))
    np.testing.assert_equal(result,[0])


def feature(ring, role='simulate', bid='test'):
    return {'type':'Feature','properties':{'id':bid,'Name':bid,'Height':9,'Floors':3,
            'End Use':'residential','Envelope':'test','simulation_role':role},
            'geometry':{'type':'Polygon','coordinates':[ring]}}


def test_concave_and_courtyard_sampling_and_roundtrip():
    ring = [[0,0],[10,0],[10,4],[4,4],[4,10],[0,10],[0,0]]
    b = building_geometry_from_feature(feature(ring))
    roof = next(s for s in b.surfaces if s.surface_type=='Roof')
    points=sample_points(roof,1,20)
    assert not ((points[:,0]>4)&(points[:,1]>4)).any()
    b2=BuildingGeometry.from_dict(b.to_dict())
    assert b2.to_dict()==b.to_dict()
    roof.rings = [[[0,0],[10,0],[10,10],[0,10],[0,0]], [[3,3],[7,3],[7,7],[3,7],[3,3]]]
    p=sample_points(roof,1,20)
    assert not ((p[:,0]>3)&(p[:,0]<7)&(p[:,1]>3)&(p[:,1]<7)).any()


def weather():
    index=pd.date_range('2023-01-01', periods=12, freq='MS')
    df=pd.DataFrame({'g':100.,'b':80.,'sun_elevation':30.,'sun_azimuth':0.},index=index)
    return SimpleNamespace(df=df, n_steps=12, timestep_seconds=3600,
                           irradiance_columns=lambda az,tilt:('g','b'))


def test_beam_only_and_weather_not_mutated_and_time_guard():
    w=weather()
    b=building_geometry_from_feature(feature([[0,0],[10,0],[10,10],[0,10],[0,0]]))
    s=b.surfaces[0]
    s.beam_factors=[.5]*12
    g,d=corrected_irradiance(s,w)
    np.testing.assert_equal(g,60)
    np.testing.assert_equal(d,40)
    np.testing.assert_equal(w.df.g.to_numpy(),100)
    s.shading_time_hash='stale'
    with pytest.raises(ValueError,match='time axis'):
        corrected_irradiance(s,w)


def test_seasonal_zero_replaces_annual_and_calendar():
    w=WindowSpec(1,.6,shading_coef=.8,shading_coef_winter=1,shading_coef_summer=0,summer_months=[4,5,6])
    f=window_factors(w,weather().df.index)
    np.testing.assert_equal(f,[1,1,1,0,0,0,1,1,1,1,1,1])
    with pytest.raises(ValueError):
        WindowSpec(1,.6,shading_coef_summer=1.1)


def test_roles_are_independent_and_obstacles_need_no_archetypes():
    a=building_geometry_from_feature(feature([[0,-10],[2,-10],[2,-8],[0,-8],[0,-10]],bid='a'))
    obstacle=building_geometry_from_feature(feature([[-20,0],[20,0],[20,2],[-20,2],[-20,0]],role='obstacle',bid='b'))
    active,report=prepare_shading([a,obstacle],weather(),{'mode':'detailed','max_samples_axis':2})
    assert active==[a] and report['roles']['b']=='obstacle'
    assert any(min(s.beam_factors)<1 for s in a.surfaces if s.beam_factors)
    prepare_shading([a,obstacle],weather(),{'mode':'detailed','roles':{'b':'ignore'}})
    # Convex isolated building cannot shade its front-facing receiving walls.
    south = next(s for s in a.surfaces if s.azimuth == 0)
    assert min(south.beam_factors)==1


def test_supplied_geo_tabular_equivalence_and_reject_detailed(tmp_path):
    args=(DATA/'ITA_Venezia-Tessera.161050_IGDG.epw',DATA/'archetypes.json',DATA/'schedules.json')
    geo=preprocess_district(DATA/'example_district.geojson',*args)
    directory=tmp_path/'tables'
    write_district_tables([b.geometry for b in geo.buildings],directory)
    factors=tmp_path/'factors.csv'
    with factors.open('w',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(['building_id','zone_id','surface_index','month','beam_factor'])
        for b in geo.buildings:
            for z in b.zones:
                for i,s in enumerate(z.geometry.surfaces):
                    if s.surface_type in ('Roof','ExtWall'):
                        writer.writerows([[b.geometry.building_id,z.geometry.zone_label,i,m,.5] for m in range(1,13)])
    cfg={'mode':'supplied','factors_file':str(factors)}
    g=preprocess_district(DATA/'example_district.geojson',*args,shading=cfg)
    t=preprocess_tabular_district(directory,*args,shading=cfg)
    pd.testing.assert_frame_equal(monthly_shading(g.buildings,g.weather).drop(columns='surface_id'),
                                 monthly_shading(t.buildings,t.weather).drop(columns='surface_id'))
    g.buildings[0].to_json(tmp_path/'building.json')
    assert BuildingInput.from_json(tmp_path/'building.json').geometry.to_dict()==g.buildings[0].geometry.to_dict()
    with pytest.raises(ValueError,match='tabular'):
        preprocess_tabular_district(directory,*args,shading={'mode':'detailed'})


def test_standalone_seasonal_and_imported_gains_replace_factors():
    from dt_prototype.Monthly_SS_simplified.model3.model3 import load_inputs, monthly_demand, building_coefficients
    source=Path(__file__).parents[1]/'src/dt_prototype/Monthly_SS_simplified/model3/example_data'
    buildings,scenarios,timeseries,*_=load_inputs(source)
    ts=timeseries[0]
    building=next(b for b in buildings if b['building_id']==ts['building_id'])
    scenario=next(s for s in scenarios if s['building_id']==ts['building_id'] and s['scenario_id']==ts['scenario_id'])
    b={**building,'shading_factor':1,'shading_factor_winter':.5,'shading_factor_summer':0,'summer_months':'6,7,8'}
    coef=building_coefficients(b,scenario)
    full=monthly_demand({**b,'shading_factor_winter':1},scenario,ts,coef)['solar_gain_kWh']
    assert monthly_demand(b,scenario,ts,coef)['solar_gain_kWh']==pytest.approx(full*.5)
    summer={**ts,'period_id':'2023-06'}
    assert monthly_demand(b,scenario,summer,coef)['solar_gain_kWh']==0
    imported={**ts,'window_solar_gain_kWh':123.}
    assert monthly_demand(b,scenario,imported,coef)['solar_gain_kWh']==pytest.approx(123.)
