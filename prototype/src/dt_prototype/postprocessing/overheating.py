"""Overheating (R1, CIBSE TM52) and thermal autonomy (R2) in free-running runs.

A run is free-running when its project configuration sets
``dynamic.heating_max_power = 0`` and ``dynamic.cooling_max_power = 0`` (the
ideal heating and cooling can deliver nothing), as in the BESTEST free-float
cases. R1 and R2 rows are computed only for such runs.

TM52 (CIBSE TM52, 2013), per zone and year, on the occupied hours of 1 May to
30 September:

- T_max = 0.33 T_rm + 21.8 (EN 15251 / EN 16798-1 category II upper limit),
  with T_rm the exponentially weighted running mean of the daily mean outdoor
  temperature (alpha = 0.8, as for IEQ2) limited to 10 to 30 C, the range of
  the adaptive model;
- dT = T_op - T_max rounded to the nearest whole degree (halves up);
- criterion 1: hours with dT >= 1 K, as a share of the occupied hours of the
  period, must not exceed 3 %;
- criterion 2: daily weighted exceedance W_e = sum over the occupied hours of a
  day of max(dT, 0) x hours must not exceed 6 on any day;
- criterion 3: dT must not exceed 4 K in any occupied hour;
- a zone that fails two or more criteria is overheating.

The building value is the worst zone (the maximum), as TM52 assesses rooms.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TM52_OUTPUTS = ("tm52_criteria_failed", "tm52_hours_pct", "tm52_daily_weighted_max", "tm52_peak_delta_K")
TM52_MONTHS = (5, 6, 7, 8, 9)
TM52_LIMITS = {"tm52_hours_pct": 3.0, "tm52_daily_weighted_max": 6.0, "tm52_peak_delta_K": 4.0}
T_RM_RANGE = (10.0, 30.0)
FREE_RUNNING = "R1 and R2 need a free-running Dynamic_RC run: dynamic.heating_max_power = 0 and cooling_max_power = 0"


def is_free_running(run) -> bool:
    dynamic = (run.manifest.get("configuration") or {}).get("dynamic") or {}
    heating, cooling = dynamic.get("heating_max_power"), dynamic.get("cooling_max_power")
    return (dynamic.get("plants") is False and not isinstance(heating, bool) and not isinstance(cooling, bool)
            and heating == 0 and cooling == 0)


def running_mean(outdoor: np.ndarray, steps_per_day: int) -> np.ndarray:
    """Per-step running mean outdoor temperature (the EN 16798-1 recursion used for IEQ2)."""
    from dt_prototype.Dynamic_RC.postprocessing.comfort import running_mean_outdoor_temperature
    days = len(outdoor) // steps_per_day
    if days * steps_per_day != len(outdoor):
        raise ValueError("the outdoor temperature must cover whole days")
    daily = np.asarray(outdoor, dtype=float).reshape(days, steps_per_day).mean(axis=1)
    return np.repeat(running_mean_outdoor_temperature(daily), steps_per_day)


def tm52_criteria(times: pd.DatetimeIndex, operative, outdoor, occupied, step_hours: float) -> dict:
    """TM52 values of one zone-year; ``outdoor`` and ``operative`` share ``times``."""
    times = pd.DatetimeIndex(times)
    operative = np.asarray(operative, dtype=float)
    steps_per_day = int(round(24.0 / step_hours))
    t_rm = np.clip(running_mean(np.asarray(outdoor, dtype=float), steps_per_day), *T_RM_RANGE)
    t_max = 0.33 * t_rm + 21.8
    delta = np.floor(operative - t_max + 0.5)
    use = np.asarray(occupied, dtype=bool) & np.isin(times.month, TM52_MONTHS) & np.isfinite(operative)
    hours = float(use.sum() * step_hours)
    if hours == 0:
        return dict(hours=0.0, tm52_hours_pct=np.nan, tm52_daily_weighted_max=np.nan, tm52_peak_delta_K=np.nan,
                    tm52_criteria_failed=np.nan)
    exceed_hours = float((use & (delta >= 1)).sum() * step_hours)
    weights = np.where(use, np.maximum(delta, 0.0), 0.0) * step_hours
    daily = pd.Series(weights, index=times).groupby(times.normalize()).sum()
    values = dict(hours=hours, tm52_hours_pct=exceed_hours / hours * 100.0,
                  tm52_daily_weighted_max=float(daily.max()), tm52_peak_delta_K=float(delta[use].max()))
    values["tm52_criteria_failed"] = float(sum(values[key] > limit for key, limit in TM52_LIMITS.items()))
    return values
