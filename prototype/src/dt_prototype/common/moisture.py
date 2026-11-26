"""Optional moisture balance, independent of the monthly sensible solver.

Humidity is kg water/kg nominal dry air (not kg/m³). The reduced psychrometric
enthalpy h=cp_da*T+h_fg*x is used consistently, neglecting vapour sensible heat
and liquid drain enthalpy. Airflow uses the existing nominal dry-air density.
See docs/moisture.md for scope, equations and the standards distinction.
"""
from dataclasses import dataclass
import math
import hashlib
import numpy as np
import pandas as pd
from .constants import AIR_SPECIFIC_HEAT, VAPOUR_LATENT_HEAT


@dataclass(frozen=True)
class MoistureOptions:
    enabled: bool = False
    humidification: bool = True
    dehumidification: bool = True
    method: str = "profile"
    seasonal: bool = True

    def __post_init__(self):
        for key in ("enabled","humidification","dehumidification","seasonal"):
            if type(getattr(self,key)) is not bool:
                raise ValueError(f"moisture.{key} must be boolean")
        if self.method not in ("profile","monthly_mean"):
            raise ValueError("moisture.method must be profile or monthly_mean")


def options(value=None):
    return value if isinstance(value,MoistureOptions) else MoistureOptions(**(value or {}))


def humidity_ratio(temperature, relative_humidity, pressure=101325.):
    t=np.asarray(temperature)
    ps=np.where(t>0,610.5*np.exp(17.269*t/(237.3+t)),610.5*np.exp(21.875*t/(265.5+t)))
    pv=np.asarray(relative_humidity)*ps
    if np.any(pv>=pressure) or np.any(pv<0):
        raise ValueError("Invalid vapour pressure")
    return .622*pv/(pressure-pv)


def operation(schedule,n):
    value=getattr(schedule,"humidity_operation",None)
    result=np.ones(n) if value is None else np.asarray(value,float)
    if result.shape!=(n,) or not np.isfinite(result).all() or (result<0).any() or (result>1).any():
        raise ValueError("humidity_operation must match the time axis and be in [0,1]")
    return result


def availability(config,index):
    from dt_prototype.Monthly_SS.simulation.config import season_mask
    opt=options(config.moisture)
    h=season_mask(index,config.heating_season) if opt.seasonal else np.ones(len(index),bool)
    c=season_mask(index,config.cooling_season) if opt.seasonal else np.ones(len(index),bool)
    return h & opt.humidification, c & opt.dehumidification


def steady_state(*, temperature, x_out, pressure, ventilation, infiltration,
                 vapour, rh_low, rh_high, ahu=None, t_out=None, heating=False,
                 humidify=True, dehumidify=True, duty=1.):
    """Steady zone mass balance including the ACTUAL mechanical supply.

    Evaluating the AHU at the same return humidity avoids counting outdoor air
    twice and includes recirculation/recovery exactly in this reduced model.
    The moisture band is enforced only when the corresponding device is enabled.
    No thermal prediction or utilisation factor enters this water balance.
    """
    if any(not math.isfinite(v) for v in (temperature,x_out,pressure,ventilation,infiltration,vapour,rh_low,rh_high,duty)):
        raise ValueError('Moisture inputs must be finite')
    if min(ventilation,infiltration,vapour,x_out)<0 or pressure<=0 or not 0<=duty<=1:
        raise ValueError('Invalid moisture flow/state or operating fraction')
    if not 0<=rh_low<=rh_high<=1:
        raise ValueError("Invalid zone RH band")
    lo=float(humidity_ratio(temperature,rh_low,pressure))
    hi=float(humidity_ratio(temperature,rh_high,pressure))
    if ventilation+infiltration<=0:
        if vapour>0:
            # A closed room can have a steady balance when a local device
            # removes its internal vapour. Without extraction, storage must
            # evolve and a steady monthly approximation has no solution.
            if dehumidify and duty>0:return hi,0.,vapour*duty,None
            raise ValueError("Monthly steady moisture balance needs air exchange or active dehumidification")
        return (lo+hi)/2,0.,0.,None
    def state(x):
        s=ahu.process(t_out,x_out,temperature,x,ventilation,heating,
                      p_atm=pressure,humidify=humidify,dehumidify=dehumidify,duty=duty) if ahu else None
        xs=s.supply_specific_humidity if s else x_out
        residual=infiltration*(x_out-x)+ventilation*(xs-x)+vapour
        return residual,s
    fl,sl=state(lo); fh,sh=state(hi)
    if fl<0 and humidify and duty>0:
        return lo,-fl*duty,0.,sl
    if fh>0 and dehumidify and duty>0:
        return hi,0.,fh*duty,sh
    # Free equilibrium within/outside the band: no artificial device load.
    # With no AHU this is analytic. With AHU the monotonic water balance is
    # solved on a broad physical domain, never by reading a dynamic prediction.
    if ahu is None:
        x=x_out+vapour/(ventilation+infiltration)
        return x,0.,0.,None
    if abs(fh-fl)>1e-16:
        candidate=max(0.,lo-fl*(hi-lo)/(fh-fl))
        residual,s=state(candidate)
        if abs(residual)<1e-12:
            return candidate,0.,0.,s
    left,right=0.,max(.1,hi*2,x_out*2)
    for _ in range(35):
        mid=(left+right)/2
        fm,_=state(mid)
        if fm>0:left=mid
        else:right=mid
    x=(left+right)/2
    return x,0.,0.,state(x)[1]


def _calculate_monthly_component(building,weather,config,zone_index=0):
    """Schedule-weighted monthly needs with an optional mean-state approximation.

    profile evaluates quasi-steady psychrometrics at the input weather/schedule
    resolution, then integrates each positive direction independently. It has
    no evolving thermal/moisture storage. monthly_mean first reduces the input
    states with humidity-operation weights; the resulting threshold bias is
    explicitly measured in the validation report.
    """
    from dt_prototype.Dynamic_RC.simulation.zone import build_zone
    from dt_prototype.Dynamic_RC.simulation.air_handling_unit import AirHandlingUnit
    opt=options(config.moisture)
    zone=build_zone(building,weather,zone_index)
    if zone.natural_ventilation:
        raise ValueError('Monthly moisture requires an explicit equivalent airflow schedule; dynamic window-opening control cannot be inferred from monthly inputs')
    schedule=building.zones[zone_index].schedule
    idx=weather.df.index; n=len(idx)
    duty=operation(schedule,n)
    hum,dehum=availability(config,idx)
    from dt_prototype.Monthly_SS.simulation.config import season_mask
    heating=season_mask(idx,config.heating_season)
    t_ref=np.where(heating,zone.heating_setpoint,zone.cooling_setpoint)
    cooling_active=season_mask(idx,config.cooling_season)&(zone.cooling_setpoint<27)
    t_ref=np.where(cooling_active & (zone.heating_setpoint<=17),zone.cooling_setpoint,t_ref)
    ahu=AirHandlingUnit.from_dict(zone.ahu,mode=config.ahu_mode) if zone.ahu else None
    values=dict(t_out=weather.df.temp_air.to_numpy(),x_out=weather.df.specific_humidity.to_numpy(),
        pressure=weather.df.pressure.to_numpy(),temperature=t_ref,ventilation=zone.ventilation_mass_flow,
        infiltration=zone.infiltration_mass_flow,vapour=zone.gains_latent/VAPOUR_LATENT_HEAT,
        rh_low=zone.humidity_setpoint_low,rh_high=zone.humidity_setpoint_high)
    rows=[]
    for month in range(1,13):
        selected=np.flatnonzero(idx.month==month)
        totals=np.zeros(6)
        states=[]
        if opt.method=='monthly_mean':
            # Group heat/cool availability separately: never average across
            # incompatible supply temperatures or device availability states.
            groups_by_state={}
            for i in selected:
                key=(bool(heating[i]),bool(hum[i]),bool(dehum[i]),bool(duty[i]>0))
                groups_by_state.setdefault(key,[]).append(i)
            groups=[np.asarray(g) for g in groups_by_state.values()]
        else:groups=[np.array([i]) for i in selected]
        for group in groups:
            i=group[0]
            weight=duty[group] if opt.method=='monthly_mean' and duty[group].sum()>0 else np.ones(len(group))
            if not weight.sum():continue
            v={k:float(np.average(a[group],weights=weight)) for k,a in values.items()}
            # Weather/reference states use operating-hour weights, but the
            # operating fraction is elapsed operating time / elapsed time.
            # Weighting duty by itself would incorrectly use sum(u²)/sum(u).
            d=float(np.mean(duty[group]))
            x,mh,md,s=steady_state(**v,ahu=ahu,heating=bool(heating[i]),
                humidify=bool(hum[i]),dehumidify=bool(dehum[i]),duty=d)
            hours=len(group)*weather.timestep_seconds/3600
            zh,zd=mh*VAPOUR_LATENT_HEAT,md*VAPOUR_LATENT_HEAT
            ah=max(s.latent_load,0.) if s else 0.
            ad=max(-s.latent_load,0.) if s else 0.
            # Additional sensible coil loads relative to the existing dry-air
            # net-coil convention. Reheat and cooling are not netted together.
            heat_extra=cool_extra=0.
            if s:
                r=1. if config.ahu_mode=='basic' else ahu.outdoor_air_ratio
                tmix=r*(v['t_out']+ahu.eta_sensible*(v['temperature']-v['t_out']))+(1-r)*v['temperature']
                net=v['ventilation']*AIR_SPECIFIC_HEAT*(s.supply_temperature-tmix)
                heat_extra=s.heating_coil_load-max(net,0.)
                cool_extra=-s.cooling_coil_load-max(-net,0.)
            totals += np.array([zh,zd,ah,ad,heat_extra,cool_extra])*hours/1000
            states.append((x,hours))
        row=dict(period_id=f'{idx[0].year}-{month:02d}')
        row.update(zip(('zone_humidification_kWh','zone_dehumidification_kWh',
            'ahu_humidification_kWh','ahu_dehumidification_kWh','ahu_reheat_adjustment_kWh',
            'ahu_cooling_adjustment_kWh'),totals))
        row['humidity_ratio_kg_kg']=float(np.average([x for x,h in states],weights=[h for x,h in states])) if states else float(np.mean(values['x_out'][selected]))
        rows.append(row)
    return pd.DataFrame(rows)


def monthly_component(building,weather,config,zone_index=0):
    """Reuse a prepared component across models; content hashing prevents stale
    results after scenario/probabilistic mutation of schedules or weather."""
    z=building.zones[zone_index]
    digest=hashlib.sha256(repr((z.geometry.net_floor_area,z.geometry.volume,z.envelope.infiltration_ach,
        z.schedule.ahu,z.schedule.natural_ventilation,weather.timestep_seconds,
        config.heating_season,config.cooling_season,config.ahu_mode,
        options(config.moisture))).encode())
    digest.update(weather.df.index.asi8.tobytes())
    for name in ('temp_air','specific_humidity','pressure'):
        digest.update(weather.df[name].to_numpy().tobytes())
    for name in ('internal_gain_latent','heating_setpoint','cooling_setpoint','humidity_setpoint_low',
                 'humidity_setpoint_high','ventilation_ach','ventilation_flow_per_area','infiltration_ach','humidity_operation'):
        v=getattr(z.schedule,name,None)
        if v is not None:digest.update(name.encode()+np.asarray(v).tobytes())
    key=digest.hexdigest()
    cache=getattr(weather,'_moisture_cache',{})
    if key not in cache:
        if len(cache)>=64:cache.pop(next(iter(cache)))
        cache[key]=_calculate_monthly_component(building,weather,config,zone_index)
    weather._moisture_cache=cache
    return cache[key].copy()


def attach_monthly(frame,building,weather,config):
    """Attach additive components to an existing monthly sensible result."""
    if not options(config.moisture).enabled:return frame
    parts=[monthly_component(building,weather,config,i) for i in range(len(building.zones))]
    for col in parts[0]:
        if col.endswith('_kWh'):
            frame[col]=sum(p[col].to_numpy() for p in parts)
    frame['humidification_kWh']=frame.zone_humidification_kWh+frame.ahu_humidification_kWh
    frame['dehumidification_kWh']=frame.zone_dehumidification_kWh+frame.ahu_dehumidification_kWh
    frame['total_heating_with_moisture_kWh']=frame.total_sensible_heating_demand_kWh+frame.humidification_kWh+frame.ahu_reheat_adjustment_kWh
    frame['total_cooling_with_moisture_kWh']=frame.total_sensible_cooling_demand_kWh+frame.dehumidification_kWh+frame.ahu_cooling_adjustment_kWh
    return frame


def standalone_component(building,timeseries):
    """Monthly-mean CSV interface using the same air-exchange units as Model 3.
    This deliberately simple option has no humidity storage or hourly bins.
    Imported prepared needs bypass this calculation and are not counted twice.
    """
    if timeseries.get('humidification_kWh') not in (None,''):
        return {k:float(timeseries.get(k,0) or 0) for k in ('humidification_kWh','dehumidification_kWh',
            'ahu_reheat_adjustment_kWh','ahu_cooling_adjustment_kWh')}
    if not int(float(building.get('latent_enabled',0) or 0)):return {}
    from .constants import AIR_DENSITY
    def value(key,default):return float(building.get(key,default) or 0)
    temp=float(timeseries['outdoor_temp_C'])
    heating=temp<(value('heating_setpoint_C',20)+value('cooling_setpoint_C',26))/2
    ref=value('heating_setpoint_C',20) if heating else value('cooling_setpoint_C',26)
    duty=float(timeseries.get('humidity_operation_fraction',1))
    if not 0<=duty<=1:raise ValueError('humidity_operation_fraction must be in [0,1]')
    ahu=None
    if value('ahu_enabled',0):
        from dt_prototype.Dynamic_RC.simulation.air_handling_unit import AirHandlingUnit
        ahu=AirHandlingUnit(sensible_recovery_eff=value('ahu_sensible_recovery_efficiency',0),
            latent_recovery_eff=value('latent_recovery_efficiency',0),outdoor_air_ratio=value('ahu_outdoor_air_ratio',1),
            supply_temperature_heating=value('ahu_supply_heating_C',ref),supply_temperature_cooling=value('ahu_supply_cooling_C',ref),
            humidity_control=bool(value('ahu_humidity_control',0)),supply_specific_humidity=value('ahu_supply_humidity_ratio',.008))
    flow=value('mechanical_ventilation_m3_h',0)*AIR_DENSITY/3600
    _,mh,md,s=steady_state(temperature=ref,x_out=float(timeseries['humidity_ratio_kg_kg']),
        pressure=float(timeseries.get('pressure_Pa',101325)),ventilation=flow,
        infiltration=value('infiltration_m3_h',0)*AIR_DENSITY/3600,
        vapour=float(timeseries.get('internal_vapour_kg_s',0)),rh_low=value('humidity_setpoint_low',.35),
        rh_high=value('humidity_setpoint_high',.55),humidify=bool(value('humidification_enabled',1)),
        dehumidify=bool(value('dehumidification_enabled',1)),duty=duty,ahu=ahu,t_out=temp,heating=heating)
    factor=VAPOUR_LATENT_HEAT*float(timeseries['days'])*24/1000
    hours=float(timeseries['days'])*24
    h=c=extra_h=extra_c=0.
    if s:
        h=max(s.latent_load,0)*hours/1000
        c=max(-s.latent_load,0)*hours/1000
        r=ahu.outdoor_air_ratio
        tmix=r*(temp+ahu.eta_sensible*(ref-temp))+(1-r)*ref
        net=flow*AIR_SPECIFIC_HEAT*(s.supply_temperature-tmix)
        extra_h=(s.heating_coil_load-max(net,0))*hours/1000
        extra_c=(-s.cooling_coil_load-max(-net,0))*hours/1000
    return dict(humidification_kWh=mh*factor+h,dehumidification_kWh=md*factor+c,
                ahu_reheat_adjustment_kWh=extra_h,ahu_cooling_adjustment_kWh=extra_c)
