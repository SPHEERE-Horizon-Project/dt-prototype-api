"""Complete sensible/latent comparison, analytic scenarios plus five EPW cases.

Run from the prototype root. Validation fixtures are development-only inputs;
the production moisture component does not import tests or depend on pytest.
"""
from pathlib import Path
from dataclasses import asdict
import sys,json,copy,time,hashlib
import argparse
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'src'),str(Path(__file__).resolve().parents[1])]
import numpy as np
import pandas as pd
from tests.Dynamic_RC.conftest import make_box_building,make_constant_weather
from dt_prototype.common.moisture import humidity_ratio
from dt_prototype.common.project import ProjectInputs
from dt_prototype.Energy_carriers.adapters import solve_cases
from dt_prototype.Monthly_SS_VBDD import VBOptions

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/moisture_20261105/verification'


def synthetic(name):
    winter=name.startswith('dry')
    temp=0. if winter else (32. if name=='hot_wet' else 20.)
    b=make_box_building(name=name,heating_setpoint=20 if winter else 16,cooling_setpoint=99 if winter else 20)
    w=make_constant_weather(t_ext=temp,n_steps=8760)
    x=.002 if winter else .014
    w.df['specific_humidity']=x
    w.df['pressure']=101325.
    b.schedule.humidity_setpoint_low[:]=.35
    b.schedule.humidity_setpoint_high[:]=.55
    b.schedule.humidity_operation=np.ones(8760)
    b.schedule.internal_gain_convective[:]=0 if winter else 5.
    if 'intermittent' in name:
        active=((w.df.index.hour>=8)&(w.df.index.hour<18)&(w.df.index.dayofweek<5)).astype(float)
        b.schedule.humidity_operation=np.asarray(active)
        b.schedule.ventilation_ach[:]*=active
    if name=='alternating':
        w.df['specific_humidity']=np.where(w.df.index.hour<12,.003,.014)
    if 'ahu' in name:
        b.schedule.ahu=dict(sensible_recovery_eff=.6,latent_recovery_eff=.4,
            outdoor_air_ratio=.4,supply_temperature_heating=20,supply_temperature_cooling=20,
            humidity_control=name.endswith('active'),supply_specific_humidity=.007)
    return b,w


def main():
    global OUT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    OUT=parser.parse_args().output.resolve()
    if OUT.exists():raise FileExistsError(OUT)
    OUT.mkdir(parents=True)
    settings=dict(heating_season=[1,365],cooling_season=[1,365],ahu_mode='extended',
        initial_temperature=20.,initial_specific_humidity=float(humidity_ratio(20,.5)),
        moisture={'enabled':True,'seasonal':False,'method':'profile'})
    tasks=[]
    for name in ('dry_constant','wet_constant','dry_intermittent','wet_intermittent',
                 'wet_ahu_passive','wet_ahu_active','alternating','hot_wet'):
        b,w=synthetic(name);tasks.append((name,b,w,copy.deepcopy(settings)))
    p=ProjectInputs.load(ROOT/'configs/example.json');district=p.preprocess()
    for b in district.buildings:
        op=copy.deepcopy(p.configuration['operating'])
        op['moisture']={'enabled':True,'method':'profile'}
        tasks.append(('epw_'+str(b.geometry.building_id),b,district.weather,op))
    results=[]; validity=[]
    for scenario,b,w,operating in tasks:
        for family,model,method in [('Dynamic_RC','5R1C','profile'),('Dynamic_RC','7R2C','profile'),
                                   ('Monthly_SS','5R1C','profile'),('Monthly_SS','5R1C','monthly_mean'),
                                   ('Monthly_SS_simplified','5R1C','profile'),('Monthly_SS_VBDD','5R1C','profile')]:
            op=copy.deepcopy(operating);op['moisture']['method']=method
            tag=family+'_'+model+'_'+method
            directory=OUT/scenario/tag
            print(scenario,tag,flush=True)
            cases=solve_cases(b,w,op,family,directory,
                dynamic_options=dict(model=model,latent=True,plants=False,pv_battery=False),zone_mode='sum')
            for case in cases:
                frame=case.total()
                fields=[c for c in frame if c.endswith('_kWh')]
                monthly=frame.groupby('period_id')[fields].sum().reset_index()
                monthly['total_heating_kWh']=monthly.zone_heating_kWh+monthly.ahu_heating_kWh+monthly.humidification_kWh
                monthly['total_cooling_kWh']=monthly.zone_cooling_kWh+monthly.ahu_cooling_kWh+monthly.dehumidification_kWh
                for row in monthly.to_dict('records'):results.append(dict(scenario=scenario,building_id=b.geometry.building_id,model=tag,**row))
            if family=='Dynamic_RC':
                raw=pd.read_csv(directory/'thermal_dynamic.csv')
                rh=[c for c in raw if c=='relative_humidity' or c.endswith('_relative_humidity')]
                bad=int((raw[rh]>1+1e-8).any(axis=1).sum())
                validity.append(dict(scenario=scenario,model=model,supersaturated_hours=bad,benchmark_eligible=(bad==0)))
    monthly=pd.DataFrame(results)
    monthly.to_csv(OUT/'monthly.csv',index=False)
    fields=[c for c in monthly if c.endswith('_kWh')]
    annual=monthly.groupby(['scenario','building_id','model'],as_index=False)[fields].sum()
    annual.to_csv(OUT/'annual.csv',index=False)
    baseline=annual[annual.model=='Dynamic_RC_5R1C_profile'].drop(columns='model')
    comparison=annual.merge(baseline,on=['scenario','building_id'],suffixes=('','_dynamic'))
    for col in fields:
        comparison[col+'_delta']=comparison[col]-comparison[col+'_dynamic']
        comparison[col+'_percent']=100*comparison[col+'_delta']/comparison[col+'_dynamic'].replace(0,np.nan)
    comparison.to_csv(OUT/'comparison.csv',index=False)
    # Continuous controlled boxes provide an independent steady moisture oracle.
    # Finite air storage is bounded explicitly, not hidden in a fitted tolerance.
    for scenario in ('dry_constant','wet_constant'):
        q=annual[(annual.scenario==scenario)&(annual.model=='Monthly_SS_5R1C_profile')].iloc[0]
        d=baseline[baseline.scenario==scenario].iloc[0]
        col='humidification_kWh' if scenario.startswith('dry') else 'dehumidification_kWh'
        assert abs(q[col]-d[col])<.01*max(q[col],1),f'Continuous latent verification failed: {scenario}'
    manifest=dict(status='passed',cases=len(tasks),validity=validity,
        python=sys.version,source_configuration=p.hashes(),
        benchmark_scope='ideal humidity control; nominal dry air; no sorption or room condenser heat',
        code_hashes={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in (ROOT/'src').rglob('*.py')})
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2))
    print(annual[['scenario','model','humidification_kWh','dehumidification_kWh']].to_string(index=False))

if __name__=='__main__':main()
