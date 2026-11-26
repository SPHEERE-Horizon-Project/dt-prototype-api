"""Independent water/enthalpy identities and latent component verification."""
import copy
from dataclasses import replace
import numpy as np
import pandas as pd
import pytest

from dt_prototype.Dynamic_RC.simulation.air_handling_unit import AirHandlingUnit
from dt_prototype.common.moisture import humidity_ratio,steady_state,monthly_component
from dt_prototype.common.constants import VAPOUR_LATENT_HEAT as HFG, AIR_DENSITY
from dt_prototype.Monthly_SS.simulation.config import SimulationConfig as MonthlyConfig
from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig as DynamicConfig
from dt_prototype.Dynamic_RC.simulation.model_base import get_model_class
from tests.Dynamic_RC.conftest import make_box_building,make_constant_weather


@pytest.mark.parametrize('humidity_control',[False,True])
@pytest.mark.parametrize('ratio',[.25,1.])
@pytest.mark.parametrize('outside',[(32.,.02),(0.,.002),(-10.,.0016)])
def test_ahu_mass_enthalpy_closure(humidity_control,ratio,outside):
    ahu=AirHandlingUnit(sensible_recovery_eff=0,humidity_control=humidity_control,
        supply_temperature_cooling=16,outdoor_air_ratio=ratio)
    state=ahu.process(*outside,25.,.019,.2,False)
    assert abs(state.moisture_residual_kg_s)<1e-12
    assert abs(state.energy_residual_W)<1e-7
    assert state.cooling_coil_load<=0 and state.heating_coil_load>=0


def test_fog_mixing_does_not_silently_delete_water():
    a=AirHandlingUnit(sensible_recovery_eff=0,outdoor_air_ratio=.5)
    s=a.process(-10.,.0016,25.,.019,.2,True)
    assert s.mixing_condensate_kg_s>0
    assert abs(s.energy_residual_W)<1e-7
    assert abs(s.moisture_residual_kg_s)<1e-12


def test_steady_zone_uses_outside_air_fraction_once():
    a=AirHandlingUnit(sensible_recovery_eff=0,latent_recovery_eff=.5,
        outdoor_air_ratio=.4,supply_temperature_heating=20)
    x,mh,md,s=steady_state(temperature=20,x_out=.002,pressure=101325,
        ventilation=.1,infiltration=.02,vapour=0,rh_low=.4,rh_high=.6,
        ahu=a,t_out=0,heating=True)
    target=float(humidity_ratio(20,.4))
    assert mh==pytest.approx((.02+.1*.4*.5)*(target-.002),rel=1e-10)
    assert md==0


@pytest.mark.parametrize('name',['5R1C','7R2C'])
def test_transient_zone_water_balance(name):
    b=make_box_building(n_steps=48)
    w=make_constant_weather(n_steps=48)
    model=get_model_class(name)(b,w,DynamicConfig(model=name,latent=True))
    x,rh,q=model.latent_balance('rhset',(.1,.02),.002,.009,1e-5,20,101325,rh_set=.4)
    storage=AIR_DENSITY*b.geometry.volume*(x-model.xm0)/w.timestep_seconds
    assert storage==pytest.approx(.02*(.002-x)+.1*(.009-x)+1e-5+q/HFG,abs=1e-15)


def test_monthly_threshold_cancellation_and_schedule_weighting():
    b=make_box_building(n_steps=8760)
    w=make_constant_weather(n_steps=8760)
    b.schedule.heating_setpoint[:]=20
    b.schedule.cooling_setpoint[:]=20
    b.schedule.humidity_setpoint_low[:]=.4
    b.schedule.humidity_setpoint_high[:]=.6
    b.schedule.internal_gain_latent[:]=0
    b.schedule.ahu=None
    # Half the hours dry, half humid, with a mean inside the humidity band.
    low=float(humidity_ratio(20,.4));high=float(humidity_ratio(20,.6))
    w.df['specific_humidity']=np.where(w.df.index.hour<12,low-.002,high+.002)
    cfg=MonthlyConfig(moisture={'enabled':True,'seasonal':False},heating_season=(1,365))
    profile=monthly_component(b,w,cfg)
    mean=monthly_component(b,w,replace(cfg,moisture={'enabled':True,'seasonal':False,'method':'monthly_mean'}))
    assert profile.zone_humidification_kWh.sum()>0
    assert profile.zone_dehumidification_kWh.sum()>0
    assert mean.zone_humidification_kWh.sum()==pytest.approx(0,abs=1e-9)
    assert mean.zone_dehumidification_kWh.sum()==pytest.approx(0,abs=1e-9)
    b.schedule.humidity_operation=(w.df.index.hour<12).astype(float).to_numpy() if hasattr((w.df.index.hour<12),'to_numpy') else np.asarray(w.df.index.hour<12,float)
    day=monthly_component(b,w,cfg)
    assert day.zone_dehumidification_kWh.sum()==0
    assert day.zone_humidification_kWh.sum()==pytest.approx(profile.zone_humidification_kWh.sum())


def test_humidity_signature_identifies_independent_exogenous_terms():
    from dt_prototype.Inverse_models.humidity_signature import fit_signature,predict_signature
    rng=np.random.default_rng(22)
    t=rng.uniform(0,32,60); x=rng.uniform(.002,.02,60)
    y=5+2*np.maximum(15-t,0)+3*np.maximum(t-22,0)+2000*np.maximum(.006-x,0)+3000*np.maximum(x-.012,0)
    data=pd.DataFrame(dict(temperature_C=t,humidity_ratio_kg_kg=x,energy_kWh=y*30,days=30))
    payload=fit_signature(data,{'enabled':True},{'heating_change_point_min_C':15.,'heating_change_point_max_C':15.,
        'cooling_change_point_min_C':22.,'cooling_change_point_max_C':22.})
    np.testing.assert_allclose(payload['coefficients_kWh_day'],[5,2,3,2000,3000],rtol=1e-8)
    np.testing.assert_allclose(predict_signature(data,payload),data.energy_kWh,rtol=1e-10)


def test_monthly_mean_preserves_fractional_operating_time():
    b=make_box_building(n_steps=8760)
    w=make_constant_weather(n_steps=8760)
    w.df['specific_humidity']=.002
    b.schedule.ahu=None
    b.schedule.heating_setpoint[:]=20
    b.schedule.humidity_setpoint_low[:]=.4
    b.schedule.humidity_setpoint_high[:]=.6
    b.schedule.humidity_operation=np.where(w.df.index.hour<12,.25,.75)
    cfg=MonthlyConfig(moisture={'enabled':True,'seasonal':False},heating_season=(1,365))
    profile=monthly_component(b,w,cfg)
    mean=monthly_component(b,w,replace(cfg,moisture={'enabled':True,'seasonal':False,'method':'monthly_mean'}))
    np.testing.assert_allclose(mean.zone_humidification_kWh,profile.zone_humidification_kWh,rtol=1e-12)


def test_monthly_mean_respects_partial_month_cooling_availability():
    b=make_box_building(n_steps=8760)
    w=make_constant_weather(n_steps=8760)
    w.df['specific_humidity']=.02
    b.schedule.ahu=None
    b.schedule.heating_setpoint[:]=20
    b.schedule.cooling_setpoint[:]=20
    b.schedule.humidity_setpoint_low[:]=.4
    b.schedule.humidity_setpoint_high[:]=.6
    cfg=MonthlyConfig(moisture={'enabled':True},heating_season=(1,365),cooling_season=(15,25))
    profile=monthly_component(b,w,cfg)
    mean=monthly_component(b,w,replace(cfg,moisture={'enabled':True,'method':'monthly_mean'}))
    assert profile.zone_dehumidification_kWh.sum()>0
    np.testing.assert_allclose(mean.zone_dehumidification_kWh,profile.zone_dehumidification_kWh,rtol=1e-12)
    # Mutating a scenario must not return a cached pre-window-opening result.
    b.schedule.natural_ventilation={'opening_fraction':.5}
    with pytest.raises(ValueError,match='explicit equivalent airflow'):
        monthly_component(b,w,cfg)


def test_closed_room_can_remove_internal_vapour_without_air_exchange():
    inputs=dict(temperature=20,x_out=.002,pressure=101325,ventilation=0,
                infiltration=0,vapour=1e-5,rh_low=.4,rh_high=.6)
    x,mh,md,_=steady_state(**inputs)
    assert x==pytest.approx(float(humidity_ratio(20,.6)))
    assert mh==0 and md==pytest.approx(inputs['vapour'])
    with pytest.raises(ValueError,match='air exchange or active dehumidification'):
        steady_state(**inputs,dehumidify=False)


def test_optional_device_routing_conserves_carriers():
    from pathlib import Path
    from dt_prototype.common.project import ProjectInputs
    from dt_prototype.Energy_carriers.config import EnergyConfig
    from dt_prototype.Energy_carriers.preprocessing import prepare_common
    from dt_prototype.Energy_carriers.engine import calculate
    root=Path(__file__).parents[1]
    d=ProjectInputs.load(root/'configs/example.json').preprocess()
    config=EnergyConfig.load(root/'configs/energy_example.json')
    b=d.buildings[0];bid=str(b.geometry.building_id)
    values=copy.deepcopy(config.data)
    template=copy.deepcopy(next(t for t in values['technologies'].values() if t['carrier']=='electricity'))
    template['performance']['coefficients']=[1.]
    for key in ('emission_efficiency','regulation_efficiency','distribution_efficiency'):template[key]=1.
    template['auxiliary_kWh_per_kWh_generated']=0.
    values['technologies']['dedicated_external_device']=template
    values['buildings'][bid]['moisture_services']={'humidification':'heating','dehumidification':'dedicated_external_device'}
    config=EnergyConfig.from_dict(values)
    frame=prepare_common(b,d.weather,config).monthly()
    baseline=calculate(frame,config,bid,resolution='monthly')
    frame['humidification_kWh']=100.
    frame['dehumidification_kWh']=200.
    wet=calculate(frame,config,bid,resolution='monthly')
    np.testing.assert_allclose(wet.intervals.gross_electricity_kWh-baseline.intervals.gross_electricity_kWh,200.)
    assert len(wet.services.service.unique())==7
    assert max(wet.check_balances().values())<1e-6


def test_inward_heat_transfer_remains_a_cooling_gain():
    from dt_prototype.Monthly_SS_VBDD.model import MonthlyInput,calculate_month
    row=MonthlyInput('a','a','a','single','single','2023-07',31,32.,20.,26.,100.,100.,0.,0.,0.,0.,1e6,100.,False,True)
    result=calculate_month(row)
    assert result['zone_cooling_kWh']==pytest.approx(100*(32-26)*31*24/1000)


def test_positive_zone_humidification_reaches_plant(monkeypatch):
    from dt_prototype.Dynamic_RC.simulation.runner import run_building
    from dt_prototype.Dynamic_RC.simulation.systems import IdealLoad
    calls=[]
    old=IdealLoad.solve
    def record(self,load,t_ext,dhw=0):
        calls.append(load)
        return old(self,load,t_ext,dhw)
    monkeypatch.setattr(IdealLoad,'solve',record)
    b=make_box_building(n_steps=24)
    b.schedule.humidity_setpoint_low[:]=.4
    b.schedule.humidity_setpoint_high[:]=.6
    w=make_constant_weather(n_steps=24)
    w.df['specific_humidity']=.002
    r=run_building(b,w,DynamicConfig(model='5R1C',latent=True,plants=True,sizing='static',dhw_tank=False))
    assert r.latent_load.max()>0
    np.testing.assert_allclose(calls[::2],r.heating_load+np.maximum(r.latent_load,0),rtol=1e-12)
