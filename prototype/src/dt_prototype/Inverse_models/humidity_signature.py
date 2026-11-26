"""Opt-in multivariate temperature/humidity energy signature.

This is an extension of 5P, not a five-parameter model or a physical moisture
solver. Temperature breakpoints are searched jointly with humidity coefficients;
sequentially fitting humidity to 5P residuals would bias correlated regressors.
"""
from itertools import combinations
import numpy as np
from dt_prototype.Monthly_SS_simplified.five_parameter import FiveParameterConfig,_grid


def features(data,settings):
    allowed={'enabled','humidification','dehumidification','low_ratio','high_ratio'}
    if set(settings)-allowed:raise ValueError('Unknown humidity regression settings')
    lo,hi=settings.get('low_ratio',.006),settings.get('high_ratio',.012)
    if not 0<=lo<hi<.1:raise ValueError('Invalid humidity regression thresholds')
    for k in ('enabled','humidification','dehumidification'):
        if k in settings and type(settings[k]) is not bool:raise ValueError(f'humidity.{k} must be boolean')
    if 'humidity_ratio_kg_kg' not in data:raise ValueError('Humidity regression requires humidity_ratio_kg_kg weather')
    x=data.humidity_ratio_kg_kg.to_numpy(float)
    if not np.isfinite(x).all() or (x<0).any() or (x>=.1).any():raise ValueError('Invalid humidity ratio regressors')
    duty=data.get('humidity_operation_fraction',np.ones(len(data)))
    return np.column_stack((np.maximum(lo-x,0)*duty*settings.get('humidification',True),
                            np.maximum(x-hi,0)*duty*settings.get('dehumidification',True)))


def fit_signature(data,settings,fit_options=None):
    cfg=FiveParameterConfig(**(fit_options or {})).validate()
    if len(data)<max(12,cfg.minimum_observations):raise ValueError('Humidity signature needs at least twelve training months; use independent holdout data')
    t=data.temperature_C.to_numpy(float)
    y=(data.energy_kWh/data.days).to_numpy(float)
    humidity=features(data,settings)
    best=None
    for th in _grid(cfg.heating_change_point_min_C,cfg.heating_change_point_max_C,cfg.change_point_step_C):
        for tc in _grid(cfg.cooling_change_point_min_C,cfg.cooling_change_point_max_C,cfg.change_point_step_C):
            if tc<th or (t<th).sum()<cfg.minimum_regime_observations or (t>tc).sum()<cfg.minimum_regime_observations:continue
            x=np.column_stack((np.ones(len(t)),np.maximum(th-t,0),np.maximum(t-tc,0),humidity))
            active=np.flatnonzero(np.any(x!=0,axis=0))
            if np.linalg.matrix_rank(x[:,active])<len(active):continue
            beta=np.zeros(5)
            full=np.linalg.lstsq(x[:,active],y,rcond=None)[0]
            candidates=[(active,full)] if np.all(full>=0) else [(np.array(c),np.linalg.lstsq(x[:,c],y,rcond=None)[0])
                for count in range(1,len(active)+1) for c in combinations(active,count)]
            for selected,b in candidates:
                if np.any(b < -1e-10):continue
                trial=beta.copy();trial[selected]=np.maximum(b,0)
                error=float(np.sum((y-x@trial)**2))
                if best is None or error<best[0]:best=(error,th,tc,trial,np.linalg.cond(x[:,active]/np.linalg.norm(x[:,active],axis=0)))
    if best is None:raise ValueError('Humidity/temperature effects are not identifiable with these training data')
    error,th,tc,beta,condition=best
    return dict(humidity_signature=True,settings=settings,coefficients_kWh_day=beta.tolist(),
                formal_parameter_count=5+int(settings.get('humidification',True))+int(settings.get('dehumidification',True)),
                heating_change_point_C=float(th),cooling_change_point_C=float(tc),
                training_sse_kWh_day_squared=error,design_condition_number=float(condition),
                warning='In-sample extended signature, not physically identified airflow or device efficiency; validate on held-out months')


def predict_signature(data,payload):
    t=data.temperature_C.to_numpy(float)
    h=features(data,payload['settings'])
    x=np.column_stack((np.ones(len(t)),np.maximum(payload['heating_change_point_C']-t,0),
                       np.maximum(t-payload['cooling_change_point_C'],0),h))
    return (x@np.asarray(payload['coefficients_kWh_day']))*data.days.to_numpy()
