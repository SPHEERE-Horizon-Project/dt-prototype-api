"""Scientific input preparation and sequential execution/provenance behaviours."""
import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from dt_prototype import study
from dt_prototype.preparation import load_setup, prepare_setup, write_json, hash_file
from dt_prototype.common.project import ProjectInputs
from dt_prototype.Assessment.quantities import ProjectQuantityContext

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def plan(tmp_path):
    setup = load_setup(ROOT/'configs/parametric_example.json')
    write_json(tmp_path/'setup.json',setup)
    data={'schema_version':'1.0','runs_csv':'runs.csv','profiles':{'p':{'setup':'setup.json','engine':'Monthly_SS'}}}
    write_json(tmp_path/'study.json',data)
    (tmp_path/'runs.csv').write_text('run_id,profile_id,input_mode,zone_count,compare_to\ngeo,p,geojson,3,\ntab,p,tabular,3,geo\n')
    return tmp_path/'study.json'


def fake_execute(recipe,attempt,prepare_only=False):
    folder=attempt/'result'
    folder.mkdir()
    frame=pd.DataFrame([dict(building_id='001',model='Monthly_SS',representation='sum',resolution='monthly',period_id='2023-01',zone_heating_kWh=123.0)])
    frame.to_csv(folder/'energy_monthly.csv',index=False)
    frame.drop(columns='period_id').assign(year=2023).to_csv(folder/'energy_annual.csv',index=False)
    return 'complete',str(folder)


@pytest.mark.parametrize('mode',['geojson','tabular'])
def test_prepared_sources_are_pinned_and_share_asset_quantities(tmp_path,mode):
    setup=load_setup(ROOT/'configs/parametric_example.json')
    before={key:hash_file(ROOT/'data/examples'/key) for key in ['archetypes.json','schedules.json','systems_templates.json']}
    out=prepare_setup(setup,tmp_path/mode,{'geometry_format':mode,'wwr':0.3,'heating_setpoint_C':21.,'pv_roof_fraction':0})
    project=ProjectInputs.load(out/'project.json')
    district=project.preprocess()
    assert len(district.buildings[0].zones)==3
    assert all(z.envelope.wwr==0.3 for z in district.buildings[0].zones)
    assert all((z.schedule.heating_setpoint==21).all() for z in district.buildings[0].zones)
    context=ProjectQuantityContext(out/'project.json')
    assert context('1','floor_area')[0]==1800
    assert context('1','roof_area')[0]==300
    assert context('1','ground_area')[0]==300
    assert before=={key:hash_file(ROOT/'data/examples'/key) for key in before}
    assert all(p.is_relative_to(out) for k,p in project.paths.items())
    with pytest.raises(FileExistsError):
        prepare_setup(setup,out)


def test_default_format_and_zero_override_are_explicit(tmp_path):
    out=prepare_setup(ROOT/'configs/parametric_example.json',tmp_path/'prepared',{'infiltration_ach':0,'wwr':0})
    p=ProjectInputs.load(out/'project.json')
    assert p.configuration['inputs']['geometry_format']=='tabular'
    b=p.preprocess().buildings[0]
    assert b.envelope.wwr==0 and b.envelope.infiltration_ach==0
    for z in b.zones:
        if z.schedule.infiltration_ach is not None:
            assert (z.schedule.infiltration_ach==0).all()


def test_numeric_geometry_sweep_changes_all_extensive_quantities(plan,tmp_path):
    (plan.parent/'runs.csv').write_text('run_id,profile_id,footprint_area_m2,n_floors,storey_height_m,net_floor_coeff\nlarge,p,500,8,4,0.8\n')
    path,cfg,_,rows=study.load_study(plan)
    recipe,_=study.resolve_job(path,cfg,rows[0])
    out=prepare_setup(recipe['setup'],tmp_path/'geometry_sweep',recipe['overrides'])
    b=ProjectInputs.load(out/'project.json').preprocess().buildings[0]
    assert b.geometry.n_floors==8 and b.geometry.height==32
    assert [z.geometry.n_floors for z in b.zones]==[1,6,1]
    assert b.geometry.footprint_area==pytest.approx(500)
    assert b.geometry.net_floor_area==pytest.approx(3200)
    assert b.geometry.volume==pytest.approx(16000)


def test_existing_tabular_cannot_reconstruct_polygons_or_repartition(tmp_path):
    setup=load_setup(ROOT/'configs/parametric_example.json')
    del setup['building']
    setup['project_config']=str(ROOT/'configs/example_tabular.json')
    with pytest.raises(ValueError,match='coordinates'):
        prepare_setup(setup,tmp_path/'geo',{'geometry_format':'geojson'})
    with pytest.raises(ValueError,match='Repartitioning'):
        prepare_setup(setup,tmp_path/'zones',{'zone_count':3})


def test_sequential_order_manifest_single_log_and_leading_zero_identity(plan,tmp_path,monkeypatch):
    calls=[]
    def execute(recipe,attempt,prepare_only=False):
        calls.append(recipe['row']['run_id'])
        return fake_execute(recipe,attempt,prepare_only)
    monkeypatch.setattr(study,'execute_job',execute)
    out=study.run_study(plan,tmp_path/'out')
    assert calls==['geo','tab']
    data=json.loads((out/'manifest.json').read_text())
    assert data['status']=='complete'
    assert len(json.loads((out/'comparisons.json').read_text())['checks'])==1
    assert pd.read_csv(out/'monthly.csv',dtype={'building_id':str}).building_id.tolist()==['001','001']
    log=pd.read_csv(out/'run_log.csv')
    assert log.run_id.tolist()==calls and log.state.tolist()==['complete','complete']
    assert log.fingerprint.notna().all()
    assert log.effective_engine.tolist()==['Monthly_SS','Monthly_SS']
    with pytest.raises(FileExistsError):
        study.run_study(plan,out)


def test_resume_hashes_sources_and_outputs_before_skipping(plan,tmp_path,monkeypatch):
    calls=[]
    def execute(recipe,attempt,prepare_only=False):
        calls.append(recipe['row']['run_id'])
        return fake_execute(recipe,attempt,prepare_only)
    monkeypatch.setattr(study,'execute_job',execute)
    out=study.run_study(plan,tmp_path/'out')
    study.run_study(plan,out,resume=True)
    assert len(calls)==2
    manifest=json.loads((out/'manifest.json').read_text())
    result=Path(manifest['jobs']['geo']['results'])/'energy_monthly.csv'
    result.write_text(result.read_text().replace('123.0','999.0'))
    study.run_study(plan,out,resume=True)
    assert calls==['geo','tab','geo']
    setup=json.loads((tmp_path/'setup.json').read_text())
    setup['building']['footprint_area_m2']=301
    write_json(tmp_path/'setup.json',setup)
    study.run_study(plan,out,resume=True)
    assert calls[-2:]==['geo','tab'] and len(calls)==5


@pytest.mark.parametrize('stop',[False,True])
def test_failure_isolation_stop_and_safe_retry(plan,tmp_path,monkeypatch,stop):
    cfg=json.loads(plan.read_text());cfg['stop_on_error']=stop;write_json(plan,cfg)
    calls=[]
    def execute(recipe,attempt,prepare_only=False):
        calls.append(recipe['row']['run_id'])
        if calls[-1]=='geo':
            raise RuntimeError('controlled failure')
        return fake_execute(recipe,attempt,prepare_only)
    monkeypatch.setattr(study,'execute_job',execute)
    out=study.run_study(plan,tmp_path/'out')
    data=json.loads((out/'manifest.json').read_text())
    assert data['status']=='failed' and data['jobs']['geo']['state']=='failed'
    assert calls==(['geo'] if stop else ['geo','tab'])
    monkeypatch.setattr(study,'execute_job',fake_execute)
    study.run_study(plan,out,resume=True)
    assert json.loads((out/'manifest.json').read_text())['status']=='complete'


def test_prepare_only_is_not_a_completed_simulation(plan,tmp_path):
    out=study.run_study(plan,tmp_path/'prepared',prepare_only=True)
    data=json.loads((out/'manifest.json').read_text())
    assert data['status']=='prepared'
    assert all(j['state']=='prepared' for j in data['jobs'].values())
    assert not (out/'monthly.csv').exists()
    assert not json.loads((out/'comparisons.json').read_text())['checks']


@pytest.mark.parametrize('text',[
 'run_id,profile_id\nx,p\nx,p\n',
 'run_id,profile_id\nCON,p\n',
 'run_id,profile_id\n../bad,p\n',
 'run_id,profile_id,zone_count\nx,p\n',
 'run_id,profile_id,bad\nx,p,1\n',
 'run_id,profile_id,compare_to\nx,p,future\n',
 'run_id,profile_id,enabled\nx,p,maybe\n',
 'run_id,profile_id,profile_id\nx,p,p\n',
])
def test_invalid_log_contracts_fail_before_execution(plan,text):
    (plan.parent/'runs.csv').write_text(text)
    with pytest.raises(ValueError):
        study.load_study(plan)


def test_ignored_vbdd_options_are_rejected_and_disabled_jobs_do_not_resolve(plan,tmp_path,monkeypatch):
    (plan.parent/'runs.csv').write_text('run_id,profile_id,engine,utilisation,enabled\nskip,p,Monthly_SS,bogus,false\nbad,p,all,fixed,true\n')
    monkeypatch.setattr(study,'execute_job',lambda *a,**k: pytest.fail('invalid selector executed'))
    out=study.run_study(plan,tmp_path/'out')
    data=json.loads((out/'manifest.json').read_text())
    assert data['jobs']['skip']['state']=='disabled'
    assert data['jobs']['bad']['state']=='failed'


def test_pair_comparison_exposes_difference(plan,tmp_path,monkeypatch):
    def execute(recipe,attempt,prepare_only=False):
        state,folder=fake_execute(recipe,attempt)
        if recipe['row']['run_id']=='tab':
            p=Path(folder)/'energy_monthly.csv'
            p.write_text(p.read_text().replace('123.0','124.0'))
        return state,folder
    monkeypatch.setattr(study,'execute_job',execute)
    out=study.run_study(plan,tmp_path/'out')
    assert json.loads((out/'manifest.json').read_text())['comparison_failures']==1


def test_disabling_a_comparison_row_does_not_run_its_check(plan,tmp_path,monkeypatch):
    (plan.parent/'runs.csv').write_text('run_id,profile_id,enabled,compare_to\ngeo,p,true,\ntab,p,false,geo\n')
    monkeypatch.setattr(study,'execute_job',fake_execute)
    out=study.run_study(plan,tmp_path/'disabled_pair')
    assert json.loads((out/'manifest.json').read_text())['status']=='complete'
    assert json.loads((out/'comparisons.json').read_text())['checks']==[]


def test_real_sequential_thermal_three_zone_route_parity(plan,tmp_path):
    cfg=json.loads(plan.read_text());cfg['profiles']['p']['workflow']='thermal';write_json(plan,cfg)
    out=study.run_study(plan,tmp_path/'real')
    data=json.loads((out/'manifest.json').read_text())
    assert data['status']=='complete',data
    assert json.loads((out/'comparisons.json').read_text())['checks'][0]['max_abs_difference']==0
