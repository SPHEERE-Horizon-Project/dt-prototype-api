"""B5: calibration from the coefficients of a ``dt-inverse-models`` 5p_monthly fit (fallback).

When only an inverse model's coefficients are available (for example data shared as parameters), the
target is the 5P signature itself: base load, heating slope and heating change point of the artifact.
The auxiliary model of both sides is the 5P regression on the artifact's training months and monthly
mean temperatures with the artifact's change points held fixed: for the artifact this returns its own
base and slopes; for the bridge prediction (VBDD algebra and the meter attribution) it is a smooth
function of the parameters. A Gauss-Newton step on the parameters matches the two (indirect
inference). The change points carry the set-point information by being fixed at the measured values;
a coarse change-point grid in the artifact lowers the efficiency, not the consistency.

Starting point for (infiltration, set point): the analytic type 1 bridge of Tronchin et al. (2019),
with the gain line eta G - o = g0 + g1 Te over the full heating months of the prepared rows:
beta = slope / a_zone (W/K), H = beta - g1, theta_h = (beta tau + g0) / H.

Uncertainty: the 5p_monthly artifact carries no coefficient covariance, so none is reported.
OpenDSM coefficients are segment-specific and do not map onto these features: they are refused.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

FEATURES = ("beta_base_kWh_day", "beta_heating_kWh_day_K", "beta_cooling_kWh_day_K")
FEATURE_SCALE = {"beta_base_kWh_day": "relative", "beta_heating_kWh_day_K": "relative",
                 "beta_cooling_kWh_day_K": "relative"}


def load_artifact(folder: Path, series_id: str | None = None) -> dict:
    """The 5p_monthly artifact of an inverse run folder and its training design."""
    from dt_prototype.common.json_io import load_json
    folder = Path(folder)
    index = load_json(folder / "model_index.json")
    models = index.get("models", [])
    if series_id is not None:
        models = [m for m in models if m["series_id"] == series_id] or models
    if not models:
        raise ValueError(f"{folder}: no model in model_index.json")
    entry = models[0]
    if entry["model_id"] != "5p_monthly":
        raise ValueError(f"bridge.inverse_artifact: model {entry['model_id']!r} cannot be used; only 5p_monthly "
                         f"coefficients map onto the bridge (OpenDSM coefficients are segment-specific)")
    artifact = load_json(folder / entry["artifact"])
    parameters = artifact["payload"]["parameters"]
    predictions = pd.read_csv(folder / "predictions.csv")
    rows = predictions[(predictions.series_id == entry["series_id"]) & (predictions.model_id == "5p_monthly")
                       & (predictions.split == "train")]
    if "quality" in rows:
        rows = rows[rows.quality.eq("valid")]
    rows = rows[rows.observed_energy_kWh.notna()]
    design = pd.DataFrame(dict(period=rows.period_id.astype(str).to_numpy(),
                               temperature_C=rows.temperature_C.to_numpy(dtype=float),
                               days=rows.days.to_numpy(dtype=float)))
    options = dict(artifact.get("options", {}) or {})
    return dict(series_id=entry["series_id"], parameters=parameters, design=design.reset_index(drop=True),
                fit_options=dict(options.get("fit", {}) or {}), artifact=str(folder / entry["artifact"]))


def fixed_change_point_fit(energy: np.ndarray, design: pd.DataFrame, target: dict) -> dict:
    """The auxiliary model of both sides: the 5P regression with the artifact's change points held fixed.

    The artifact's base and slopes are the least-squares solution of its own data at its own change points,
    so this function of the simulated meter equals them exactly at the true parameters, and it is smooth in
    the parameters (a grid change point is not). Slopes below zero are set to zero, as in the 5P.
    """
    t = design.temperature_C.to_numpy(dtype=float)
    y = np.asarray(energy, float) / design.days.to_numpy(dtype=float)
    columns = [np.ones_like(t), np.maximum(0.0, target["heating_change_point_C"] - t)]
    cooling = target.get("beta_cooling_kWh_day_K", 0.0) > 0
    if cooling:
        columns.append(np.maximum(0.0, t - target["cooling_change_point_C"]))
    X = np.column_stack(columns)
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    for _ in range(3):                      # non-negative slopes, as the 5P bounds them
        negative = [i for i in range(1, len(beta)) if beta[i] < 0]
        if not negative:
            break
        keep = [i for i in range(len(beta)) if i not in negative]
        beta = np.zeros(len(beta))
        beta[keep] = np.linalg.lstsq(X[:, keep], y, rcond=None)[0]
    out = dict(beta_base_kWh_day=float(beta[0]), beta_heating_kWh_day_K=float(beta[1]))
    if cooling:
        out["beta_cooling_kWh_day_K"] = float(beta[2])
    return out


def features_of(fit: dict, active: list[str]) -> np.ndarray:
    return np.array([fit[name] for name in active], float)


def scales(target: np.ndarray, active: list[str]) -> np.ndarray:
    return np.array([max(abs(t), 1e-6) if FEATURE_SCALE[name] == "relative" else FEATURE_SCALE[name]
                     for t, name in zip(target, active)])


def analytic_start(prepared_by_year: dict, attributions: dict, target: dict, design: pd.DataFrame,
                   values: dict, dh_dn: float) -> dict:
    """Type 1 bridge for (infiltration, set point) from the slope and change point of the signature."""
    gains, temps, a_zone = [], [], []
    for year, prepared in prepared_by_year.items():
        rows = prepared.rows
        table = attributions[year].set_index("period_id")
        for month in design.period[design.period.str[:4] == str(year)]:
            part = rows[rows.period_id == month]
            if part.empty or not part.heating_enabled.all() or (part.H_heating_W_K < 0.99 * rows.groupby(
                    "zone_id").H_heating_W_K.transform("max").loc[part.index]).any():
                continue
            gains.append(float((part.eta_heating * part.gains_W - part.heating_offset_W).sum()))
            temps.append(float(part.outdoor_temp_C.iloc[0]))
            a_zone.append(float(table.loc[month].a_zone_heating))
    if len(gains) < 3:
        return dict(status="not_applicable", reason="fewer than three full heating months in the design")
    g1, g0 = np.polyfit(temps, gains, 1)
    beta = target["beta_heating_kWh_day_K"] * 1000.0 / 24.0 / float(np.mean(a_zone))
    h = beta - g1
    theta_h = (beta * target["heating_change_point_C"] + g0) / h
    first = next(iter(prepared_by_year.values()))
    h_now = float(first.rows.groupby("zone_id").H_heating_W_K.max().sum())
    n = values["infiltration_ach"] + (h - h_now) / dh_dn
    return dict(status="ok", infiltration_ach=float(n), heating_setpoint_C=float(theta_h), gain_line_g0_W=float(g0),
                gain_line_g1_W_K=float(g1), slope_W_K=float(beta), H_W_K=float(h))


def solve(predict_design, target: np.ndarray, active: list[str], artifact_parameters: dict, design: pd.DataFrame,
          start: np.ndarray, low: np.ndarray, high: np.ndarray, max_iterations: int, step_fraction: float = 0.01):
    """Gauss-Newton on the scaled feature mismatch; predict_design(theta) gives the meter on the design rows."""
    scale = scales(target, active)
    span = high - low
    theta = np.clip(np.asarray(start, float), low, high)
    history, stop = [], "max_iterations"

    def features(t):
        return features_of(fixed_change_point_fit(predict_design(t), design, artifact_parameters), active)
    current = features(theta)
    for iteration in range(1, max_iterations + 1):
        residual = (target - current) / scale
        J = []
        for i in range(len(theta)):
            step = step_fraction * span[i]
            moved = theta.copy()
            moved[i] = moved[i] + step if moved[i] + step <= high[i] else moved[i] - step
            J.append((features(moved) - current) / scale / (moved[i] - theta[i]))
        J = np.column_stack(J)
        delta = np.linalg.lstsq(J, residual, rcond=None)[0]
        accepted = False
        for factor in (1.0, 0.5, 0.25, 0.125):
            trial = np.clip(theta + factor * delta, low, high)
            trial_features = features(trial)
            if np.sum(((target - trial_features) / scale) ** 2) <= np.sum(residual ** 2):
                accepted = True
                break
        history.append(dict(iteration=iteration, **{f"theta_{i}": float(v) for i, v in enumerate(trial)},
                            mismatch=float(np.sqrt(np.sum(((target - trial_features) / scale) ** 2))),
                            accepted=accepted))
        if not accepted:
            stop = "no_descent"
            break
        moved = trial - theta
        theta, current = trial, trial_features
        if np.all(np.abs(moved) <= 1e-5 * span):
            stop = "converged"
            break
    return dict(theta=theta, features=current, target=target, stop_reason=stop, history=history,
                mismatch_scaled=((target - current) / scale).tolist())


def active_features(target_parameters: dict, n_parameters: int) -> list[str]:
    """Base load and heating slope at the artifact's change points; the cooling slope when it is not zero."""
    active = ["beta_base_kWh_day", "beta_heating_kWh_day_K"]
    if target_parameters.get("beta_cooling_kWh_day_K", 0.0) > 0:
        active.append("beta_cooling_kWh_day_K")
    if n_parameters > len(active):
        raise ValueError(f"{n_parameters} parameters but only {len(active)} signature features: the coefficient "
                         f"bridge identifies at most {len(active)}")
    return active


def finite(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)
