"""Analytical footprint bounds, physical conservation and real route parity."""
from copy import deepcopy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dt_prototype import study
from dt_prototype.preparation import load_setup, parametric_feature, rectangle_feature, prepare_setup, write_json
from dt_prototype.common.preprocessing.geometry import building_geometry_from_feature, ring_area
from dt_prototype.common.preprocessing.tabular_geometry import write_district_tables, load_district_tables
from dt_prototype.common.preprocessing.building_input import preprocess_geometries
from dt_prototype.common.preprocessing.shading import sample_points, prepare_shading
from dt_prototype.Energy_carriers.adapters import solve_cases, energy_inputs, zone_allocations
from dt_prototype.Energy_carriers.preprocessing import prepare_common
from dt_prototype.Energy_carriers.config import EnergyConfig
from dt_prototype.Energy_carriers.engine import calculate

ROOT = Path(__file__).resolve().parents[1]
SHAPES = ['rectangle', 'L', 'H', 'T', 'U', 'courtyard']


def building(shape, count=3, rotation=0):
    b = deepcopy(load_setup(ROOT / 'configs/parametric_example.json')['building'])
    b.update(shape=shape, zone_count=count, orientation_deg=rotation)
    return b


def expected_bounds(shape):
    # Independent union/cut-out areas and complete exterior + courtyard perimeter.
    a = b = .25
    fraction = {'rectangle': 1, 'L': a+b-a*b, 'T': a+b-a*b,
                'U': 2*a+(1-2*a)*b, 'H': 2*a+(1-2*a)*b,
                'courtyard': 1-(1-2*a)*(1-2*b)}[shape]
    x, y = math.sqrt(400/fraction), math.sqrt(225/fraction)
    perimeter = (4*(1-a)*x + 4*(1-b)*y if shape == 'courtyard' else
                 2*x+(4-2*b)*y if shape in ('U', 'H') else 2*(x+y))
    return x, y, perimeter


@pytest.mark.parametrize('shape', SHAPES)
@pytest.mark.parametrize('count', [1, 2, 3])
@pytest.mark.parametrize('rotation', [0, 37])
def test_shapes_conserve_floor_plate_volume_mass_and_complete_perimeter(shape, count, rotation):
    f = parametric_feature(building(shape, count, rotation))
    rings = f['geometry']['coordinates']
    assert all(r[0] == r[-1] for r in rings)
    assert ring_area(rings[0]) > 0
    assert all(ring_area(r) < 0 for r in rings[1:])
    assert len(rings) == (2 if shape == 'courtyard' else 1)
    g = building_geometry_from_feature(f)
    assert len(g.zones) == count
    assert g.footprint_area == pytest.approx(300)
    assert g.net_floor_area == pytest.approx(1800)
    assert g.volume == pytest.approx(5400)
    _, _, perimeter = expected_bounds(shape)
    totals = {'ExtWall': perimeter*18, 'Roof': 300, 'GroundFloor': 300,
              'IntFloor': 1500, 'IntCeiling': 1500}
    for kind, expected in totals.items():
        assert sum(s.area for s in g.surfaces if s.surface_type == kind) == pytest.approx(expected)
    height = 0
    for z in g.zones:
        vertices = [v for s in z.surfaces if s.surface_type == 'ExtWall' for v in s.vertices]
        assert min(v[2] for v in vertices) == pytest.approx(height)
        height += z.n_floors*3
        assert max(v[2] for v in vertices) == pytest.approx(height)
    x, y, _ = expected_bounds(shape)
    angle = math.radians(-rotation)
    points = [(p[0]*math.cos(angle)-p[1]*math.sin(angle),
               p[0]*math.sin(angle)+p[1]*math.cos(angle)) for p in rings[0]]
    assert max(p[0] for p in points)-min(p[0] for p in points) == pytest.approx(x)
    assert max(p[1] for p in points)-min(p[1] for p in points) == pytest.approx(y)


def test_rectangle_legacy_coordinates_and_properties_are_unchanged():
    b = building('rectangle')
    b.pop('shape')
    actual = rectangle_feature(b)
    assert actual == parametric_feature(b) == parametric_feature({**b, 'shape': 'rectangle'})
    assert actual['geometry']['coordinates'] == [[[0., 0.], [20., 0.], [20., 15.], [0., 15.], [0., 0.]]]
    assert 'shape' not in actual['properties']
    with pytest.raises(ValueError, match='only accepts rectangle'):
        rectangle_feature(building('L'))


@pytest.mark.parametrize('override', [
    {'shape': 'circle'}, {'shape': None}, {'shape': True},
    {'wing_width_fraction': 0}, {'wing_width_fraction': -.1},
    {'wing_width_fraction': float('nan')}, {'wing_width_fraction': True},
    {'wing_depth_fraction': float('inf')}, {'wing_depth_fraction': '0.2'},
    {'wing_depth_fraction': 1}, {'shape': 'U', 'wing_width_fraction': .5},
    {'shape': 'H', 'wing_width_fraction': .6},
    {'shape': 'courtyard', 'wing_depth_fraction': .5},
    {'shape': 'rectangle', 'wing_width_fraction': .25},
    {'wing_width_fraction': 1e-12},
    {'shape': 'H', 'wing_depth_fraction': 1e-30},
    {'shape': 'T', 'wing_width_fraction': 1e-30},
    {'shape': 'U', 'wing_depth_fraction': 1e-30},
    {'shape': 'courtyard', 'wing_depth_fraction': 1e-30},
])
def test_invalid_or_ignored_shape_parameters_fail(override):
    with pytest.raises(ValueError):
        parametric_feature({**building('L'), **override})


@pytest.mark.parametrize('shape', SHAPES[1:])
def test_nondefault_proportions_and_rotation_preserve_polygon_topology(shape):
    from dt_prototype.common.preprocessing.shading import _inside
    b = building(shape)
    b.update(wing_width_fraction=.2, wing_depth_fraction=.3, aspect_ratio=2)
    f = parametric_feature(b)
    rings = f['geometry']['coordinates']
    x = max(p[0] for p in rings[0]); y = max(p[1] for p in rings[0])
    # Grid centres avoid edges; compare polygon containment to unions of bars.
    xx, yy = np.meshgrid((np.arange(40)+.5)/40, (np.arange(40)+.5)/40)
    u, v = xx.ravel(), yy.ravel()
    vertical = (u < .2) if shape == 'L' else (abs(u-.5) < .1) if shape == 'T' else ((u < .2) | (u > .8))
    horizontal = (v > .7) if shape == 'T' else (abs(v-.5) < .15) if shape == 'H' else (v < .3)
    if shape == 'courtyard':
        horizontal |= v > .7
    np.testing.assert_array_equal(_inside(np.column_stack((u*x, v*y)), rings), vertical | horizontal)
    assert building_geometry_from_feature(f).footprint_area == pytest.approx(300)


def test_courtyard_walls_face_the_void_and_roof_sampling_excludes_it():
    g = building_geometry_from_feature(parametric_feature(building('courtyard')))
    roof = next(s for s in g.surfaces if s.surface_type == 'Roof')
    x, y, _ = expected_bounds('courtyard')
    samples = sample_points(roof, 1, 20)
    assert not ((samples[:, 0] > x*.25) & (samples[:, 0] < x*.75)
                & (samples[:, 1] > y*.25) & (samples[:, 1] < y*.75)).any()
    walls = [s for s in g.zones[0].surfaces if s.surface_type == 'ExtWall']
    assert len(walls) == 8
    for s in walls[4:]:
        p = np.asarray(s.vertices).mean(axis=0)
        direction = np.array([math.sin(math.radians(s.azimuth)), math.cos(math.radians(s.azimuth))])
        assert np.dot(direction, np.array([x/2, y/2])-p[:2]) > 0
    weather = SimpleNamespace(df=pd.DataFrame({'g': 100., 'b': 80., 'sun_elevation': [10., 80.],
        'sun_azimuth': 0.}, index=pd.date_range('2023-01-01', periods=2, freq='h')),
        n_steps=2, irradiance_columns=lambda az, tilt: ('g', 'b'))
    prepare_shading([g], weather, {'mode': 'detailed', 'max_samples_axis': 3})
    receiver = next(s for s in walls[4:] if abs(s.azimuth) < 1e-8)
    assert receiver.beam_factors[0] < receiver.beam_factors[1]


@pytest.fixture(scope='module')
def shape_districts(tmp_path_factory):
    folder = tmp_path_factory.mktemp('shape_routes')
    result = {}
    for shape in SHAPES[1:]:
        g = building_geometry_from_feature(parametric_feature(building(shape, rotation=23)))
        write_district_tables([g], folder/shape)
        tab = load_district_tables(folder/shape)
        args = [ROOT/'data/examples/ITA_Venezia-Tessera.161050_IGDG.epw',
                ROOT/'data/examples/archetypes.json', ROOT/'data/examples/schedules.json']
        result[shape] = [preprocess_geometries([g], *args), preprocess_geometries(tab, *args)]
    return result


@pytest.mark.parametrize('shape', SHAPES[1:])
@pytest.mark.parametrize('family,model', [('Dynamic_RC', '5R1C'), ('Dynamic_RC', '7R2C'),
    ('Monthly_SS', '5R1C'), ('Monthly_SS_simplified', '5R1C'), ('Monthly_SS_VBDD', '5R1C')])
def test_shape_forward_methods_and_carrier_zone_results_match_between_routes(shape_districts, tmp_path, shape, family, model):
    energy = EnergyConfig.load(ROOT/'configs/energy_example.json')
    frames = []
    for i, district in enumerate(shape_districts[shape]):
        b = district.buildings[0]
        common = prepare_common(b, district.weather, energy)
        assert common.metadata['roof_area_m2'] == pytest.approx(300)
        cases = solve_cases(b, district.weather, {'heating_season': [288, 120], 'cooling_season': [152, 273],
            'ahu_mode': 'extended', 'initial_temperature': 15., 'initial_specific_humidity': .0105},
            family, tmp_path/str(i), dynamic_options={'model': model, 'latent': False, 'plants': False,
            'pv_battery': False}, zone_mode='both')
        bundle = []
        for case in cases:
            converted = calculate(energy_inputs(case, common), energy, '1', resolution=case.resolution)
            assert np.isfinite(case.total().select_dtypes('number')).all().all()
            bundle.append((case.total(), converted.monthly(), zone_allocations(case, common, converted)))
        frames.append(bundle)
    assert len(frames[0]) == len(frames[1])
    for expected, actual in zip(*frames):
        for a, b in zip(expected, actual):
            pd.testing.assert_frame_equal(a, b, check_exact=True)


def test_study_shape_overrides_resolve_prepare_and_are_logged(tmp_path):
    setup = load_setup(ROOT/'configs/parametric_example.json')
    write_json(tmp_path/'setup.json', setup)
    write_json(tmp_path/'study.json', {'schema_version': '1.0', 'runs_csv': 'runs.csv',
        'profiles': {'p': {'setup': 'setup.json', 'engine': 'Monthly_SS'}}})
    (tmp_path/'runs.csv').write_text('run_id,profile_id,shape,wing_width_fraction,wing_depth_fraction\nu,p,U,0.2,0.3\n')
    out = study.run_study(tmp_path/'study.json', tmp_path/'out', prepare_only=True)
    manifest = json.loads((out/'manifest.json').read_text())
    assert manifest['status'] == 'prepared'
    recipe = manifest['jobs']['u']['recipe']
    assert recipe['overrides']['shape'] == 'U'
    assert recipe['overrides']['wing_width_fraction'] == .2
    assert pd.read_csv(out/'run_log.csv').effective_shape.tolist() == ['u']
    before = manifest['jobs']['u']['fingerprint']
    (tmp_path/'runs.csv').write_text('run_id,profile_id,shape,wing_width_fraction,wing_depth_fraction\nu,p,H,0.2,0.3\n')
    study.run_study(tmp_path/'study.json', out, prepare_only=True, resume=True)
    after = json.loads((out/'manifest.json').read_text())['jobs']['u']
    assert after['fingerprint'] != before
    assert Path(after['attempt']).name == 'a002'


@pytest.mark.parametrize('override', [{'shape': 'L'}, {'wing_width_fraction': .2}])
def test_shape_overrides_cannot_silently_modify_existing_datasets(tmp_path, override):
    setup = load_setup(ROOT/'configs/parametric_example.json')
    setup.pop('building')
    with pytest.raises(ValueError, match='parametric building recipe'):
        prepare_setup(setup, tmp_path/'invalid', override)


@pytest.mark.parametrize('bad', [True, None])
def test_invalid_shape_keeps_failure_isolated_and_later_jobs_prepare(tmp_path, bad):
    setup = load_setup(ROOT/'configs/parametric_example.json')
    write_json(tmp_path/'good.json', setup)
    setup['building']['shape'] = bad
    write_json(tmp_path/'bad.json', setup)
    write_json(tmp_path/'study.json', {'schema_version': '1.0', 'runs_csv': 'runs.csv',
        'profiles': {'good': {'setup': 'good.json'}, 'bad': {'setup': 'bad.json'}}})
    (tmp_path/'runs.csv').write_text('run_id,profile_id\nbad,bad\ngood,good\n')
    out = study.run_study(tmp_path/'study.json', tmp_path/'out', prepare_only=True)
    manifest = json.loads((out/'manifest.json').read_text())
    assert manifest['jobs']['bad']['state'] == 'failed'
    assert 'shape must be' in manifest['jobs']['bad']['diagnostic']
    assert manifest['jobs']['good']['state'] == 'prepared'
