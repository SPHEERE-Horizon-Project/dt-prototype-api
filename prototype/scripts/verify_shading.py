"""Regenerate five case studies across input routes and shading methods.

Run from the prototype root: python scripts/verify_shading.py
Outputs are versioned; existing results are never overwritten. Physics comparisons
are kept separate from route equivalence and sampling-convergence evidence.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import sys
import argparse
import platform
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import numpy as np
import pandas as pd
from dt_prototype.common.project import ProjectInputs
from dt_prototype.common.preprocessing.building_input import preprocess_tabular_district
from dt_prototype.common.preprocessing.shading import export_shading, monthly_shading
from dt_prototype.common.preprocessing.tabular_geometry import write_district_tables
from dt_prototype.Energy_carriers.adapters import solve_cases, THERMAL
from dt_prototype.Monthly_SS_VBDD import VBOptions

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/shading_20261105/verification'


def main():
    global OUT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUT)
    OUT=parser.parse_args().output.resolve()
    if OUT.exists():
        raise FileExistsError(f'Refusing to overwrite {OUT}')
    OUT.mkdir(parents=True)
    project=ProjectInputs.load(ROOT/'configs/example.json')
    districts={}
    districts['geo_off']=project.preprocess()
    tables=OUT/'tabular_geometry'
    write_district_tables([b.geometry for b in districts['geo_off'].buildings],tables)
    args=[project.paths[k] for k in ('weather_epw','envelopes','schedules')]
    districts['tab_off']=preprocess_tabular_district(tables,*args,systems_path=project.paths['systems'])
    cfg=copy.deepcopy(project.configuration)
    cfg['shading']={'mode':'detailed','sample_spacing_m':5.,'max_samples_axis':6}
    detailed=type(project)(project.config_path,cfg,project.paths)
    print('Calculating detailed scene',flush=True)
    districts['geo_detailed']=detailed.preprocess()
    # A denser independent pass quantifies sampling error on this actual scene.
    cfg2=copy.deepcopy(cfg)
    cfg2['shading'].update(sample_spacing_m=2.5,max_samples_axis=12)
    print('Calculating refined scene',flush=True)
    refined=type(project)(project.config_path,cfg2,project.paths).preprocess()
    districts['geo_refined']=refined
    a=monthly_shading(districts['geo_detailed'].buildings,refined.weather)
    b=monthly_shading(refined.buildings,refined.weather)
    convergence=a[['building_id','zone_id','surface_index','month','shaded_beam_kWh_m2']].copy()
    convergence['refined_beam_kWh_m2']=b.shaded_beam_kWh_m2
    convergence['difference_kWh_m2']=convergence.shaded_beam_kWh_m2-convergence.refined_beam_kWh_m2
    convergence.to_csv(OUT/'sampling_convergence.csv',index=False)
    supply=a[['building_id','zone_id','surface_index','month','beam_factor']].copy()
    supply['beam_factor']=supply.beam_factor.fillna(1.) # no beam energy to lose in these months
    factors=OUT/'supplied_factors.csv'
    supply.to_csv(factors,index=False)
    supplied=copy.deepcopy(project.configuration)
    supplied['shading']={'mode':'supplied','factors_file':str(factors)}
    ps=ProjectInputs(project.config_path,supplied,{**project.paths,'shading_factors':factors})
    districts['geo_supplied']=ps.preprocess()
    districts['tab_supplied']=preprocess_tabular_district(tables,*args,shading=supplied['shading'])
    rows=[]
    elapsed={}
    specs=[('Dynamic_RC',rc,'direct',VBOptions()) for rc in ('5R1C','7R2C')]
    specs += [(family,'5R1C','direct',VBOptions()) for family in ('Monthly_SS','Monthly_SS_simplified','Monthly_SS_VBDD')]
    specs += [('Monthly_SS_VBDD','5R1C','temperature_linear',VBOptions()),
              ('Monthly_SS_VBDD','5R1C','direct',VBOptions('fixed'))]
    for mode,district in districts.items():
        start=time.perf_counter()
        directory=OUT/mode
        directory.mkdir()
        export_shading(district,directory)
        for building in district.buildings:
            for family,rc,solar,vb in specs:
                tag=f'{family}_{rc}_{solar}_{vb.utilisation}'
                print(mode,building.name,tag,flush=True)
                cases=solve_cases(building,district.weather,project.configuration['operating'],family,
                    directory/str(building.geometry.building_id)/tag,
                    dynamic_options={**project.configuration['dynamic'],'model':rc},
                    zone_mode='both',vb_solar=solar,vb_options=vb)
                for case in cases:
                    monthly=case.total().groupby('period_id')[THERMAL].sum()
                    for period,values in monthly.iterrows():
                        rows.append(dict(mode=mode,building_id=str(building.geometry.building_id),
                            building_name=building.name,model=case.name,representation=case.representation,
                            period_id=period,**values.to_dict()))
        elapsed[mode]=time.perf_counter()-start
    monthly=pd.DataFrame(rows)
    monthly['heating_kWh']=monthly.zone_heating_kWh+monthly.ahu_heating_kWh
    monthly['cooling_kWh']=monthly.zone_cooling_kWh+monthly.ahu_cooling_kWh
    keys=['building_id','building_name','model','representation']
    columns=THERMAL+['heating_kWh','cooling_kWh']
    annual=monthly.groupby(['mode']+keys,as_index=False)[columns].sum()
    monthly.to_csv(OUT/'monthly.csv',index=False)
    annual.to_csv(OUT/'annual.csv',index=False)
    checks={}
    for geo,tab in [('geo_off','tab_off'),('geo_supplied','tab_supplied')]:
        left=annual[annual['mode']==geo].set_index(keys)[columns].sort_index()
        right=annual[annual['mode']==tab].set_index(keys)[columns].sort_index()
        np.testing.assert_allclose(left,right,rtol=1e-9,atol=1e-6)
        checks[f'{geo}_vs_{tab}_max_abs_kWh']=float(np.max(np.abs(left-right)))
    base=annual[annual['mode']=='geo_off'].drop(columns='mode')
    change=annual[annual['mode']=='geo_detailed'].merge(base,on=keys,suffixes=('','_off'))
    for name in ('heating_kWh','cooling_kWh'):
        change[name+'_delta']=change[name]-change[name+'_off']
        change[name+'_delta_percent']=100*change[name+'_delta']/change[name+'_off'].replace(0,np.nan)
    change.to_csv(OUT/'shading_effect.csv',index=False)
    refinement=annual[annual['mode']=='geo_refined'].merge(
        annual[annual['mode']=='geo_detailed'].drop(columns='mode'),on=keys,suffixes=('','_default'))
    for name in ('heating_kWh','cooling_kWh'):
        refinement[name+'_delta']=refinement[name]-refinement[name+'_default']
        refinement[name+'_delta_percent']=100*refinement[name+'_delta']/refinement[name+'_default'].replace(0,np.nan)
    refinement.to_csv(OUT/'sampling_energy_effect.csv',index=False)
    summary=dict(status='passed',input_routes=['geojson','tabular'],buildings=5,
        environment=dict(python=platform.python_version(), numpy=np.__version__, pandas=pd.__version__),
        original_input_hashes=project.hashes(),checks=checks,simulation_seconds=elapsed,
        detailed=districts['geo_detailed'].shading_report,refined=refined.shading_report,
        convergence_max_abs_beam_kWh_m2=float(convergence.difference_kWh_m2.abs().max()),
        code_hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'src').rglob('*.py')})
    (OUT/'verification.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary|{'code_hashes':'recorded'},indent=2),flush=True)


if __name__=='__main__':
    main()
