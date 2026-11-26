"""B6: the calibrated result on the reference year, its uncertainty band and the cross-check.

The reference year is the setup's own ``weather_epw`` and ``calendar_year`` (decision I8). The result
at the estimate is the reference run of the calibrated engine (the run that ``dt-calibrate`` freezes).

Sensitivity ``J_ref = dE_ref/dtheta``:

- monthly engines: by the bridge algebra on the reference year (preparations only, no engine run);
  the series follow the attribution of the reference run itself;
- other engines (Dynamic_RC): the balance paths are linearised from one engine run per parameter
  (counted in the budget); the series follow the same attribution.

Bands (annual and monthly, meter series and useful heat):

- statistical: ``u_stat^2 = J_ref Cov J_ref'``, expanded with ``t(0.975; dof)``;
- meter efficiency (Type B): the result recalculated at the two Type B estimates with the meter
  coefficients scaled by ``(1 -/+ s)``; the half-range is a standard uncertainty (``s`` is a relative
  standard deviation);
- combined: ``u_c = sqrt(u_stat^2 + u_B^2)``, expanded with the same ``t`` (conservative: the
  Type B term has infinite degrees of freedom).

Model form and the weather approximation are reported with their size where known, never added to
the band.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import extract as ex

USEFUL = ("useful_heating_kWh", "useful_cooling_kWh")
CHECK_KEYS = {"predictions", "model_id", "annual_sd_kWh"}
COVERAGE = 1.96
NOTE_MONTHLY = ("The band covers the parameter (statistical) and meter-efficiency uncertainty. The engine is the "
                "bridge algebra itself, so the estimate carries no engine bias; model-form error against the "
                "building shows only in the residual checks and the holdout, and is not in the band.")
NOTE_DYNAMIC = ("The band covers the parameter (statistical) and meter-efficiency uncertainty only. The engine "
                "({engine}) differs from the bridge algebra: the consistency step removes the bias of the "
                "auxiliary estimate, but the model-form uncertainty of the engine against the building (dynamic "
                "start-up, schedules, the partial-operation months excluded from the rows) is not in the band and "
                "may be larger than it. Its size is indicated by the consistency shift below and by the "
                "model-form flags; read the band as a lower bound of the total uncertainty.")
NOTE_METER = ("The calibration reproduces the measured consumption, so an error in the generation efficiency "
              "moves the useful heat much more than the meter energy: read the meter-energy band for the "
              "normalised consumption and the useful-heat band for the demand.")


def statistical_sd(jacobian: np.ndarray, covariance: np.ndarray) -> np.ndarray:
    """Standard deviation of linear functionals ``g = J theta`` of the estimate: ``sqrt(diag(J Cov J'))``.

    ``jacobian`` has the parameters on its last axis (any leading shape)."""
    J = np.asarray(jacobian, float)
    return np.sqrt(np.maximum(np.einsum("...i,ij,...j->...", J, np.asarray(covariance, float), J), 0.0))


def validate_check(value, base: Path) -> dict:
    """``bridge.reference_check``: a dt-inverse-models predictions file (or its folder), or an object
    ``{predictions, model_id?, annual_sd_kWh?}``."""
    if isinstance(value, str):
        value = dict(predictions=value)
    if not isinstance(value, dict) or set(value) - CHECK_KEYS or "predictions" not in value:
        raise ValueError(f"bridge.reference_check must be a path or an object with {sorted(CHECK_KEYS)} "
                         f"(predictions required)")
    if not isinstance(value["predictions"], str) or not value["predictions"].strip():
        raise ValueError("bridge.reference_check.predictions must be a file path")
    path = (base / value["predictions"]).resolve()
    if path.is_dir():
        path = path / "predictions.csv"
    if not path.is_file():
        raise ValueError(f"bridge.reference_check: predictions file not found: {path}")
    frame = pd.read_csv(path, dtype={"series_id": str, "model_id": str, "period_id": str})
    if not {"series_id", "model_id", "predicted_energy_kWh"} <= set(frame) or \
            not ({"period_id"} <= set(frame) or {"interval_start"} <= set(frame)):
        raise ValueError(f"bridge.reference_check: {path.name} needs series_id, model_id, predicted_energy_kWh and "
                         f"period_id or interval_start (a dt-inverse-models predictions file)")
    model_id = value.get("model_id")
    if model_id is not None and (not isinstance(model_id, str) or model_id not in set(frame.model_id)):
        raise ValueError(f"bridge.reference_check.model_id {model_id!r} is not in {path.name}")
    sd = value.get("annual_sd_kWh")
    if sd is not None and (isinstance(sd, bool) or not isinstance(sd, (int, float)) or not math.isfinite(sd)
                           or sd < 0):
        raise ValueError("bridge.reference_check.annual_sd_kWh must be a finite number >= 0")
    return dict(predictions=path, model_id=model_id, annual_sd_kWh=None if sd is None else float(sd))


def _inverse_annual(check: dict, series_id: str, year: int) -> dict:
    frame = pd.read_csv(check["predictions"], dtype={"series_id": str, "model_id": str, "period_id": str})
    frame = frame[frame.series_id == series_id]
    if frame.empty:
        return dict(status="incomplete", reason=f"series {series_id!r} is not in the predictions file")
    models = sorted(set(frame.model_id))
    model = check["model_id"]
    if model is None:
        if len(models) != 1:
            return dict(status="incomplete", reason=f"several models {models} for {series_id!r}: set "
                                                    f"bridge.reference_check.model_id")
        model = models[0]
    frame = frame[frame.model_id == model]
    months = frame.period_id.astype(str).str[:7] if "period_id" in frame else frame.interval_start.astype(str).str[:7]
    if months.duplicated().any() or months.str[5:7].nunique() != 12 or len(frame) != 12:
        return dict(status="incomplete", model_id=model,
                    reason="the predictions must cover the 12 months of one year once each")
    if frame.predicted_energy_kWh.isna().any():
        return dict(status="incomplete", model_id=model, reason="missing predictions")
    years = sorted({int(m[:4]) for m in months})
    return dict(status="ok", model_id=model, annual_kWh=float(frame.predicted_energy_kWh.sum()), years=years,
                year_matches_reference=years == [year])


class Evaluator:
    """Monthly meter series and useful heat on the reference year as a function of the parameters."""

    def __init__(self, *, setup, workspace, names, low, high, theta, columns, building_id, reference_run, period,
                 engine, model, diagnostics, model_label, representation, engine_monthly, folder):
        self.names, self.theta = list(names), np.asarray(theta, float)
        self.low, self.high = np.asarray(low, float), np.asarray(high, float)
        self.span = self.high - self.low
        self.workspace, self.period, self.engine_monthly = workspace, period, engine_monthly
        self.base_values = self._values(self.theta)
        prepared = workspace.prepare(self.base_values, period)
        temperatures = prepared.monthly.set_index("period_id").outdoor_temp_C
        self.table = ex.attribution(reference_run, building_id, representation, columns, temperatures, model=model_label)
        self.months = list(prepared.monthly.period_id)
        self.runs = 0
        rows = ex.run_rows(reference_run, building_id, model_label, representation)
        self.engine_paths = rows.set_index("period_id")[[f"{p}_kWh" for p in ex.PATHS]].reindex(self.months)
        self.identity = None
        if engine_monthly:
            self.identity = ex.identity_check(prepared, reference_run, building_id, model_label, representation)
            if self.identity > 1e-6:
                raise RuntimeError(f"the reference run differs from the bridge paths by {self.identity:.3g}")
        self.derivatives = None
        if not engine_monthly:
            self.derivatives = []
            for i, name in enumerate(self.names):
                moved, step = self.moved(i)
                run = ex.energy_run(setup, self._values(moved), folder / f"jacobian_{name}", engine, model, diagnostics)
                self.runs += 1
                other = ex.run_rows(run, building_id, model_label, representation).set_index("period_id")
                other = other[[f"{p}_kWh" for p in ex.PATHS]].reindex(self.months)
                self.derivatives.append((other - self.engine_paths) / step)

    def _values(self, theta) -> dict:
        return {n: float(v) for n, v in zip(self.names, theta)}

    def moved(self, i: int):
        """Forward step of 1 % of the bound range (backward at the upper bound), as the estimator's Jacobian."""
        step = 0.01 * self.span[i]
        moved = self.theta.copy()
        moved[i] = moved[i] + step if moved[i] + step <= self.high[i] else moved[i] - step
        return moved, moved[i] - self.theta[i]

    def _factors(self, current: dict) -> dict:
        out = {}
        if "dhw_scale" in current:
            out["dhw"] = current["dhw_scale"] / self.base_values["dhw_scale"]
        if "heating_generation_scale" in current:
            out["generation"] = self.base_values["heating_generation_scale"] / current["heating_generation_scale"]
        return out

    def paths(self, theta) -> pd.DataFrame:
        theta = np.asarray(theta, float)
        if self.engine_monthly:
            return self.workspace.prepare(self._values(theta), self.period).monthly
        frame = self.engine_paths.copy()
        for i, derivative in enumerate(self.derivatives):
            frame = frame + derivative * (theta[i] - self.theta[i])
        frame.columns = list(ex.PATHS)
        return frame.reset_index()

    def frame(self, theta, scale: dict | None = None) -> pd.DataFrame:
        """Months x quantities: one column per series (meter energy) plus the useful heating and cooling."""
        paths = self.paths(theta)
        predicted = ex.predict(self.table, paths, scale, self._factors(self._values(theta)))
        out = predicted.pivot(index="period_id", columns="series_id", values="predicted_kWh").reindex(self.months)
        indexed = paths.set_index("period_id").reindex(self.months)
        out["useful_heating_kWh"] = (indexed.zone_heating + indexed.ahu_heating).to_numpy()
        out["useful_cooling_kWh"] = (indexed.zone_cooling + indexed.ahu_cooling).to_numpy()
        return out

    def lumped(self, theta) -> dict:
        prepared = self.workspace.prepare(self._values(theta), self.period)
        values = ex.lumped(prepared)
        return {k: values[k] for k in ("H_heating_full_W_K", "balance_temperature_C", "useful_gains_W_m2")}


def _lumped_jacobian(evaluator: Evaluator, base: dict) -> dict:
    out = {}
    for i in range(len(evaluator.names)):
        moved, step = evaluator.moved(i)
        other = evaluator.lumped(moved)
        for key, value in base.items():
            if value is None or other[key] is None:
                continue
            out.setdefault(key, np.zeros(len(evaluator.names)))[i] = (other[key] - value) / step
    return out


def reference_band(*, config: dict, folder: Path, workspace, names, low, high, theta, covariance, t_quantile, dof,
                   type_b: dict, consistency: dict | None, binding, columns: dict, main_id: str, building_id: str,
                   reference_run: Path, reference_epw: Path, reference_year: int, engine_monthly: bool,
                   model_label: str, flags: list[str], periods) -> dict:
    """Write ``reference_monthly.csv``, ``reference_annual.json`` and ``reference_check.json``."""
    from .run import _json
    bridge = config["bridge"]
    period = ex.Period(reference_year, "epw", reference_epw, reference_epw, {})
    evaluator = Evaluator(setup=config["setup"], workspace=workspace, names=names, low=low, high=high, theta=theta,
                          columns=columns, building_id=building_id, reference_run=reference_run, period=period,
                          engine=config["engine"], model=config["model"], diagnostics=config["diagnostics"],
                          model_label=model_label, representation=config["representation"],
                          engine_monthly=engine_monthly, folder=folder / "reference")
    theta = np.asarray(theta, float)
    base = evaluator.frame(theta)
    quantities = list(base.columns)
    # the result at the estimate equals the engine's reference run (the frozen run)
    run_rows = ex.run_rows(reference_run, building_id, model_label, config["representation"]).set_index("period_id")
    run_values = {sid: run_rows[column].reindex(evaluator.months).to_numpy(dtype=float) for sid, column in columns.items()}
    deviation = max(float(np.max(np.abs(base[sid].to_numpy() - v) / np.maximum(np.abs(v), 1.0)))
                    for sid, v in run_values.items())
    if deviation > 1e-6:
        raise RuntimeError(f"the reference attribution misses the reference run by {deviation:.3g}")

    # ---- statistical: J Cov J' ----
    p = len(names)
    jac = np.zeros((len(evaluator.months), len(quantities), p))
    for i in range(p):
        moved, step = evaluator.moved(i)
        jac[:, :, i] = (evaluator.frame(moved)[quantities].to_numpy() - base[quantities].to_numpy()) / step
    statistical = covariance is not None
    if statistical:
        monthly_sd = statistical_sd(jac, covariance)
        annual_j = jac.sum(axis=0)
        annual_sd = statistical_sd(annual_j, covariance)
    else:
        monthly_sd = np.full((len(evaluator.months), len(quantities)), np.nan)
        annual_sd = np.full(len(quantities), np.nan)
        annual_j = jac.sum(axis=0)

    # ---- Type B: meter efficiency ----
    s = bridge["meter_efficiency_relative_sd"]
    useful_columns = {f"{p_}_kWh" for p_ in ex.PATHS}
    type_b_status, theta_low, theta_high = "not_computed", None, None
    if isinstance(type_b, dict) and type_b.get("status") == "replaced":
        type_b_status = "in_posterior"
    elif isinstance(type_b, dict) and "low_efficiency_estimate" in type_b:
        low_b = np.array([type_b["low_efficiency_estimate"][n] for n in names])
        high_b = np.array([type_b["high_efficiency_estimate"][n] for n in names])
        if binding is not None:
            delta = np.linalg.solve(np.asarray(binding, float), high_b - low_b) / 2.0
            high_b, low_b = theta + delta, theta - delta
            type_b_status = "computed_structural"
        else:
            type_b_status = "computed"
        theta_low = np.clip(low_b, evaluator.low, evaluator.high)
        theta_high = np.clip(high_b, evaluator.low, evaluator.high)
    elif s == 0:
        type_b_status = "efficiency_known"
    if theta_low is not None:
        scaled = lambda f: {sid: f for sid, column in columns.items() if column not in useful_columns}  # noqa: E731
        at_low = evaluator.frame(theta_low, scaled(1.0 + s))[quantities].to_numpy()
        at_high = evaluator.frame(theta_high, scaled(1.0 - s))[quantities].to_numpy()
        monthly_b = np.abs(at_high - at_low) / 2.0
        annual_b = np.abs(at_high.sum(axis=0) - at_low.sum(axis=0)) / 2.0
    else:
        monthly_b = np.zeros_like(base[quantities].to_numpy())
        annual_b = np.zeros(len(quantities))

    t = float(t_quantile) if t_quantile is not None and math.isfinite(t_quantile) else math.nan
    stat_m = np.nan_to_num(monthly_sd, nan=0.0)
    stat_a = np.nan_to_num(annual_sd, nan=0.0)
    combined_m = np.sqrt(stat_m ** 2 + monthly_b ** 2)
    combined_a = np.sqrt(stat_a ** 2 + annual_b ** 2)

    # ---- monthly table ----
    records = []
    values = base[quantities].to_numpy()
    for m, month in enumerate(evaluator.months):
        for q, quantity in enumerate(quantities):
            records.append(dict(period_id=month, quantity=quantity,
                                kind="useful" if quantity in USEFUL else "meter",
                                column=columns.get(quantity, quantity),
                                value_kWh=float(values[m, q]),
                                statistical_sd_kWh=float(monthly_sd[m, q]),
                                statistical_half_width_kWh=float(t * monthly_sd[m, q]) if statistical else math.nan,
                                meter_efficiency_u_kWh=float(monthly_b[m, q]),
                                combined_u_kWh=float(combined_m[m, q]),
                                combined_half_width_kWh=float(t * combined_m[m, q]) if math.isfinite(t) else math.nan))
    pd.DataFrame(records).to_csv(folder / "reference_monthly.csv", index=False)

    # ---- annual ----
    annual = {}
    totals = values.sum(axis=0)
    for q, quantity in enumerate(quantities):
        half = t * combined_a[q] if math.isfinite(t) else math.nan
        annual[quantity] = dict(
            kind="useful" if quantity in USEFUL else "meter", column=columns.get(quantity, quantity),
            value_kWh=float(totals[q]),
            statistical_sd_kWh=float(annual_sd[q]) if statistical else None,
            statistical_95_kWh=[float(totals[q] - t * annual_sd[q]), float(totals[q] + t * annual_sd[q])]
            if statistical else None,
            meter_efficiency_u_kWh=float(annual_b[q]),
            combined_u_kWh=float(combined_a[q]) if statistical or theta_low is not None else None,
            combined_95_kWh=[float(totals[q] - half), float(totals[q] + half)] if math.isfinite(half) else None,
            sensitivity_kWh_per_unit=dict(zip(names, annual_j[q].tolist())))
    main_b = annual[main_id]["meter_efficiency_u_kWh"]
    useful_b = annual["useful_heating_kWh"]["meter_efficiency_u_kWh"]
    ratio = useful_b / main_b if main_b > 0 else (math.inf if useful_b > 0 else None)

    # ---- lumped values on the reference year ----
    lumped0 = evaluator.lumped(theta)
    lumped_j = _lumped_jacobian(evaluator, lumped0)
    lumped = {}
    for key, value in lumped0.items():
        entry = dict(value=value)
        if value is not None and key in lumped_j and statistical:
            sd = float(statistical_sd(lumped_j[key], covariance))
            entry.update(statistical_sd=sd, statistical_95=[value - t * sd, value + t * sd])
        if value is not None and theta_low is not None:
            lo, hi = evaluator.lumped(theta_low)[key], evaluator.lumped(theta_high)[key]
            if lo is not None and hi is not None:
                entry["meter_efficiency_u"] = abs(hi - lo) / 2.0
        lumped[key] = entry

    # ---- model form ----
    model_form = dict(included_in_band=False, flags=list(flags),
                      note=NOTE_MONTHLY if engine_monthly else NOTE_DYNAMIC.format(engine=model_label))
    if consistency is not None:
        auxiliary = np.array([consistency["auxiliary_estimate"][n] for n in names])
        clipped = np.clip(auxiliary, evaluator.low, evaluator.high)
        at_aux = evaluator.frame(clipped)[quantities].to_numpy().sum(axis=0)
        model_form.update(
            consistency_shift=dict(zip(names, (theta - auxiliary).tolist())),
            auxiliary_estimate_result_kWh={main_id: float(at_aux[quantities.index(main_id)]),
                                           "useful_heating_kWh": float(at_aux[quantities.index("useful_heating_kWh")])},
            indicator_kWh={main_id: float(at_aux[quantities.index(main_id)] - totals[quantities.index(main_id)]),
                           "useful_heating_kWh": float(at_aux[quantities.index("useful_heating_kWh")]
                                                       - totals[quantities.index("useful_heating_kWh")])},
            indicator_definition="the reference-year result at the auxiliary (bridge-only) estimate minus the result "
                                 "at the structural estimate" + ("" if engine_monthly else
                                                                 "; linearised from the engine runs of J_ref"))
    weather = [dict(year=p_.year, max_abs_shift_K=max(abs(m["shift_K"]) for m in p_.report["months"].values()))
               for p_ in periods if p_.kind == "monthly_mean"]
    result = dict(
        reference=dict(epw=str(reference_epw), year=reference_year, run=str(reference_run)),
        engine=config["engine"], model=config["model"], parameters=dict(zip(names, theta.tolist())),
        annual=annual, lumped=lumped,
        method=dict(
            sensitivity="bridge algebra on the reference year (preparations)" if engine_monthly else
            f"balance paths linearised from {evaluator.runs} engine runs on the reference year",
            statistical="u^2 = J_ref Cov J_ref'; 95 % with t(0.975; dof)" if statistical else
            "not available: no parameter covariance (coefficient bridge)",
            meter_efficiency=dict(status=type_b_status, relative_sd=s,
                                  definition="half the difference of the result at the two Type B estimates, meter "
                                             "coefficients scaled by (1 -/+ s); a standard uncertainty"),
            combined="u_c = sqrt(u_stat^2 + u_B^2); 95 % with the same t (conservative)",
            t_quantile=t if math.isfinite(t) else None, dof=dof, reference_attribution_deviation=deviation,
            reference_identity_with_bridge_paths=evaluator.identity),
        meter_efficiency_ratio_useful_to_meter=ratio, meter_efficiency_note=NOTE_METER,
        model_form=model_form,
        weather_approximation=dict(included_in_band=False, periods=weather,
                                   note="measured periods from monthly mean temperatures (solar, wind and humidity "
                                        "of the reference year); the size of the effect on the estimate is not "
                                        "quantified" if weather else "every measured period has its own EPW"),
        engine_runs=evaluator.runs)
    _json(folder / "reference_annual.json", result)

    # ---- cross-check against the inverse model's normalisation ----
    check_settings = bridge.get("reference_check")
    if check_settings is None:
        check = dict(status="not_requested")
    else:
        inverse = _inverse_annual(check_settings, main_id, reference_year)
        check = dict(inverse, predictions=str(check_settings["predictions"]), series_id=main_id,
                     bridge_annual_kWh=annual[main_id]["value_kWh"],
                     bridge_sd_kWh=annual[main_id]["combined_u_kWh"])
        if inverse["status"] == "ok":
            sd_b, sd_i = annual[main_id]["combined_u_kWh"], check_settings["annual_sd_kWh"]
            difference = inverse["annual_kWh"] - annual[main_id]["value_kWh"]
            check.update(difference_kWh=difference,
                         relative_difference=difference / max(abs(annual[main_id]["value_kWh"]), 1.0),
                         inverse_sd_kWh=sd_i,
                         inverse_sd_note=None if sd_i is not None else
                         "the inverse prediction carries no uncertainty and none is assumed: the test uses the "
                         "bridge uncertainty only")
            parts = [v for v in (sd_b, sd_i) if v is not None]
            if not parts or not any(v > 0 for v in parts):
                check.update(status="not_assessed", reason="no uncertainty on either side")
            else:
                limit = COVERAGE * math.sqrt(sum(v ** 2 for v in parts))
                check.update(limit_kWh=limit, status="consistent" if abs(difference) <= limit else "inconsistent",
                             definition="consistent if |dE| <= 1.96 sqrt(sd_bridge^2 + sd_inverse^2) "
                                        "(a flag, not an error)")
    _json(folder / "reference_check.json", check)
    return dict(runs=evaluator.runs, annual=result, check=check)
