"""``dt-calibrate --method bridge``: configuration checks and the run (B1 + B2).

The calibrated simulation stays referenced to the setup's own weather (the
reference year). The measured periods enter through the prepared balance rows
and the per-period forward runs that score the result.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import estimate as est
from . import extract as ex
from . import indirect as ind
from . import priors as pr
from . import reference as rf

BRIDGE_KEYS = {"weighting", "relative_meter_sd", "partial_months", "meter_efficiency_relative_sd",
               "max_iterations", "consistency", "consistency_iterations", "target", "inverse_artifact", "submeters",
               "reference_check", "covariance"}
SUBMETER_KEYS = {"observations", "series"}
SUBMETER_SERIES_KEYS = {"building_id", "simulated_column", "description"}
PARTIAL = ("auto", "exclude", "keep")
CONSISTENCY = ("auto", "off", "on")
TARGETS = ("meter", "inverse_artifact")
MONTHLY_ENGINES = ("Monthly_SS", "Monthly_SS_VBDD")
MIN_EXTRA_ROWS = 3
HOLDOUT_SD_FLOOR = 0.001   # relative: lower limit of the holdout prediction sd (D2)
EXCLUDED_NOISE_FLOOR = 0.02  # relative meter noise used at least in the excluded-month check (D3)
EXCLUDED_LIMIT = 5.0       # sigma limit of the excluded-month check (D3)


def _number(value, label, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{label} must be between {low} and {high}")
    return float(value)


def _attributable(column: str) -> bool:
    if column in {f"{p}_kWh" for p in ex.PATHS} | {f"{p}_delivered_kWh" for p in ex.PATHS}:
        return True
    if column in ex.ELECTRIC_COLUMNS or column in ex.BASE_ONLY_COLUMNS or column in ex.DHW_COLUMNS:
        return True
    return (column.startswith("gross_") or column.startswith("imported_")) and column.endswith("_kWh")


def validate(data: dict, path: Path, parameters: list[dict], holdout: list[str], series: dict, engine: str) -> dict:
    """Checks of the bridge-specific fields of a calibration configuration (before any run)."""
    if "periods" not in data or "bridge" not in data:
        raise ValueError("the bridge method needs periods and a bridge block")
    for index, item in enumerate(parameters):
        if item.get("feature") is not None:
            raise ValueError("feature applies to the signature method only")
        if "prior" in item:
            item["prior"] = pr.validate_prior(item, f"parameters[{index}]")
    ex.check_parameters(parameters)
    if "seed" in data:
        raise ValueError("seed applies to the sampled method only")
    periods = ex.validate_periods(data["periods"], path.parent)
    settings = data["bridge"]
    if not isinstance(settings, dict) or set(settings) - BRIDGE_KEYS:
        raise ValueError(f"bridge: unknown fields {sorted(set(settings) - BRIDGE_KEYS) if isinstance(settings, dict) else settings}")
    if "meter_efficiency_relative_sd" not in settings:
        raise ValueError("bridge.meter_efficiency_relative_sd is required (0 means the efficiency is known)")
    weighting = settings.get("weighting", "ols")
    if weighting not in est.WEIGHTINGS:
        raise ValueError(f"bridge.weighting must be one of {list(est.WEIGHTINGS)}")
    relative = settings.get("relative_meter_sd")
    if weighting == "wls_relative":
        relative = _number(relative, "bridge.relative_meter_sd", 1e-6, 1.0)
    elif relative is not None:
        raise ValueError("bridge.relative_meter_sd applies to weighting wls_relative only")
    partial = settings.get("partial_months", "auto")
    if partial not in PARTIAL:
        raise ValueError(f"bridge.partial_months must be one of {list(PARTIAL)}")
    consistency = settings.get("consistency", "auto")
    if consistency not in CONSISTENCY:
        raise ValueError(f"bridge.consistency must be one of {list(CONSISTENCY)}")
    consistency_active = consistency == "on" or (consistency == "auto" and engine not in MONTHLY_ENGINES)
    consistency_iterations = settings.get("consistency_iterations", 6)
    if type(consistency_iterations) is not int or not 1 <= consistency_iterations <= 20:
        raise ValueError("bridge.consistency_iterations must be an integer between 1 and 20")
    target = settings.get("target", "meter")
    if target not in TARGETS:
        raise ValueError(f"bridge.target must be one of {list(TARGETS)}")
    artifact = None
    if target == "inverse_artifact":
        value = settings.get("inverse_artifact")
        artifact = (path.parent / value).resolve() if isinstance(value, str) else None
        if artifact is None or not (artifact / "model_index.json").is_file():
            raise ValueError("bridge.inverse_artifact must be a dt-inverse-models output folder (model_index.json)")
        if engine not in MONTHLY_ENGINES:
            raise ValueError("the coefficient bridge (target inverse_artifact) is available for monthly engines only; "
                             "with a dynamic engine calibrate on the meter (consistency step)")
        if consistency == "on":
            raise ValueError("bridge.consistency 'on' applies to target meter only")
        if "submeters" in settings or any(item.get("prior") for item in parameters):
            raise ValueError("target inverse_artifact uses the artifact's coefficients only: no sub-meters, no priors")
        consistency_active = False
    elif "inverse_artifact" in settings:
        raise ValueError("bridge.inverse_artifact applies to target inverse_artifact only")
    covariance = settings.get("covariance", "auto")
    if covariance not in est.COVARIANCES:
        raise ValueError(f"bridge.covariance must be one of {list(est.COVARIANCES)}")
    iterations = settings.get("max_iterations", 8)
    if type(iterations) is not int or not 1 <= iterations <= 50:
        raise ValueError("bridge.max_iterations must be an integer between 1 and 50")
    eta_sd = _number(settings["meter_efficiency_relative_sd"], "bridge.meter_efficiency_relative_sd", 0.0, 0.5)
    main_id, main_meta = next(iter(series.items()))
    submeters, extra = None, []
    if "submeters" in settings:
        block = settings["submeters"]
        if not isinstance(block, dict) or set(block) != SUBMETER_KEYS:
            raise ValueError(f"bridge.submeters needs exactly {sorted(SUBMETER_KEYS)}")
        observations = (path.parent / block["observations"]).resolve() if isinstance(block["observations"], str) else None
        if observations is None or not observations.is_file():
            raise ValueError("bridge.submeters.observations: file not found")
        items = block["series"]
        if not isinstance(items, dict) or not items:
            raise ValueError("bridge.submeters.series must be a non-empty object")
        checked = {}
        for sid, meta in items.items():
            label = f"bridge.submeters.series[{sid!r}]"
            if sid == main_id:
                raise ValueError(f"{label}: the id is the main series' id")
            if not isinstance(meta, dict) or set(meta) - SUBMETER_SERIES_KEYS or \
                    {"building_id", "simulated_column"} - set(meta):
                raise ValueError(f"{label}: needs building_id and simulated_column (optional description)")
            if meta["building_id"] != main_meta["building_id"]:
                raise ValueError(f"{label}: sub-meters must belong to the metered building "
                                 f"{main_meta['building_id']!r}")
            if not _attributable(meta["simulated_column"]):
                raise ValueError(f"{label}: column {meta['simulated_column']!r} cannot be attributed to the "
                                 f"balance paths")
            checked[sid] = dict(meta)
        submeters = dict(observations=observations, series=checked)
        extra.append(observations)
    years = {p["year"] for p in periods}
    for month in holdout:
        if int(month[:4]) not in years:
            raise ValueError(f"holdout month {month} is outside the periods {sorted(years)}")
    training = 12 * len(periods) - len(holdout)
    if training < len(parameters) + MIN_EXTRA_ROWS:
        raise ValueError(f"{training} training months for {len(parameters)} parameters: at least "
                         f"{len(parameters) + MIN_EXTRA_ROWS} are needed")
    extra += [p["source"] for p in periods]
    if artifact is not None:
        extra += [artifact / "model_index.json", artifact / "predictions.csv"]
    check = rf.validate_check(settings["reference_check"], path.parent) if "reference_check" in settings else None
    if check is not None:
        extra.append(check["predictions"])
    # B6: the reference-year sensitivity costs one engine run per parameter for engines other than the
    # monthly ones (the monthly engines use the bridge algebra)
    reference_runs = 0 if engine in MONTHLY_ENGINES else len(parameters)
    return dict(periods=periods, weighting=weighting, relative_meter_sd=relative, partial_months=partial,
                consistency=consistency, consistency_active=consistency_active,
                consistency_iterations=consistency_iterations, target=target, inverse_artifact=artifact,
                max_iterations=iterations, meter_efficiency_relative_sd=eta_sd, submeters=submeters,
                reference_check=check, reference_runs=reference_runs, extra_inputs=extra, covariance=covariance,
                minimum_runs=3 * len(periods) + 1 + (len(periods) if consistency_active else 0) + reference_runs)


# --------------------------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------------------------- #
def _json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, default=_default) + "\n", encoding="utf-8", newline="\n")


def _default(value):
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, Path):
        return str(value)
    return str(value)


def _measured(observations: Path, clock: dict, series: dict) -> pd.DataFrame:
    from dt_prototype.postprocessing.alignment import measured_months
    months = measured_months(observations, clock, series)
    months["aligned"] = (months.measured_hours - months.month_hours).abs() < 1e-9
    return months


def run_bridge(config: dict, out: Path):
    from dt_prototype import calibration as cal
    from dt_prototype.postprocessing.alignment import simulated_column
    from dt_prototype.preparation import source_project
    bridge = config["bridge"]
    folder = out / "bridge"
    folder.mkdir()
    runs = 0
    project = source_project(config["setup"], {})
    reference_epw = Path(project["inputs"]["weather_epw"]).resolve()
    reference_year = int(project["inputs"].get("calendar_year", 2023))
    periods = ex.materialise_periods(bridge["periods"], reference_epw, folder / "weather")
    main_id, main_meta = next(iter(config["series"].items()))
    building_id = main_meta["building_id"]
    columns = {main_id: simulated_column(main_meta, f"measured.series[{main_id!r}]")}
    measured = [_measured(config["observations"], config["clock"], config["series"])]
    if bridge["submeters"]:
        sub = bridge["submeters"]
        columns.update({sid: meta["simulated_column"] for sid, meta in sub["series"].items()})
        measured.append(_measured(sub["observations"], config["clock"], sub["series"]))
    measured = pd.concat(measured, ignore_index=True).set_index(["series_id", "period"])
    names = [item["name"] for item in config["parameters"]]
    low = np.array([item["low"] for item in config["parameters"]])
    high = np.array([item["high"] for item in config["parameters"]])
    start = np.array([item["start"] for item in config["parameters"]])
    values = lambda theta: {n: float(v) for n, v in zip(names, theta)}  # noqa: E731
    start_values = values(start)

    def factors_of(current: dict) -> dict:
        """dhw_scale and heating_generation_scale act on the attribution terms relative to the start."""
        out = {}
        if "dhw_scale" in current:
            out["dhw"] = current["dhw_scale"] / start_values["dhw_scale"]
        if "heating_generation_scale" in current:
            out["generation"] = start_values["heating_generation_scale"] / current["heating_generation_scale"]
        return out

    prior_mean, prior_sd = pr.arrays(config["parameters"])
    workspace = ex.Workspace(config["setup"], building_id, folder / "prepared")

    # ---- attribution per period (base run at the start values, verification run perturbed) ----
    attributions, verification, identity = {}, {}, {}
    first = workspace.prepare(values(start), periods[0])
    representation = ex.representation_for(first.zones)
    for period in periods:
        prepared = workspace.prepare(values(start), period)
        weather = dict(weather_epw=str(period.epw), calendar_year=period.year)
        base = ex.energy_run(config["setup"], dict(values(start), **weather), folder / "attribution" / f"{period.year}_base",
                             ex.ATTRIBUTION_ENGINE, None)
        perturbed_values = dict(values(start))
        for i, name in enumerate(names):   # only the calibrated parameters: they are what moves the paths
            step = ex.VERIFY_STEP[name]
            perturbed_values[name] += step if start[i] + step <= high[i] else -step
        check = ex.energy_run(config["setup"], dict(perturbed_values, **weather),
                              folder / "attribution" / f"{period.year}_verify", ex.ATTRIBUTION_ENGINE, None)
        runs += 2
        table = ex.attribution(base, building_id, representation, columns,
                               prepared.monthly.set_index("period_id").outdoor_temp_C)
        try:
            verification[period.year] = ex.verify_attribution(table, check, building_id, representation,
                                                              factors=factors_of(perturbed_values))
        except ValueError as error:
            if "dhw_scale" in names and _solar_thermal(base, building_id):
                raise ValueError(f"{error}. With dhw_scale calibrated on a meter that carries solar-thermal DHW, the "
                                 f"collector regime (collector- or demand-limited) can change between the runs: fix "
                                 f"dhw_scale, or calibrate it on a DHW meter without the solar-thermal netting") from None
            raise
        identity[period.year] = ex.identity_check(prepared, base, building_id, ex.ATTRIBUTION_ENGINE, representation)
        if identity[period.year] > 1e-6:
            raise RuntimeError(f"the bridge paths differ from the Monthly_SS run by {identity[period.year]:.3g} "
                               f"in {period.year}")
        attributions[period.year] = table
    attribution_all = pd.concat([t.assign(year=y) for y, t in attributions.items()], ignore_index=True)
    attribution_all.to_csv(folder / "attribution.csv", index=False)

    # ---- rows ----
    holdout = set(config["holdout"])
    candidate_rows = []
    engine_monthly = config["engine"] in MONTHLY_ENGINES
    exclude_partial = bridge["partial_months"] == "exclude" or (bridge["partial_months"] == "auto" and engine_monthly)
    for period in periods:
        table = attributions[period.year].set_index(["series_id", "period_id"])
        flags = workspace.prepare(values(start), period).monthly.set_index("period_id")
        for sid in columns:
            for month in period.months:
                key = (sid, month)
                record = dict(series_id=sid, period=month, year=period.year, column=columns[sid])
                coefficients = table.loc[key]
                heating = coefficients.a_zone_heating > 0 or coefficients.a_ahu_heating > 0
                cooling = coefficients.a_zone_cooling > 0 or coefficients.a_ahu_cooling > 0
                dhw = coefficients.a_dhw > 0 and coefficients.q_dhw > 0 and "dhw_scale" in names
                if key not in measured.index or not bool(measured.loc[key].aligned):
                    reason = "not_measured"
                elif month in holdout:
                    reason = "holdout"
                elif not (heating or cooling or dhw):
                    reason = "independent_of_parameters"
                elif exclude_partial and ((heating and flags.loc[month].partial_heating)
                                          or (cooling and flags.loc[month].partial_cooling)):
                    reason = "partial_operation"
                else:
                    reason = "used"
                record.update(reason=reason, measured_kWh=float(measured.loc[key].measured_kWh)
                              if key in measured.index else math.nan,
                              no_zone_heating=bool(flags.loc[month].zone_heating <= 0))
                candidate_rows.append(record)
    rows = pd.DataFrame(candidate_rows)
    used = rows[rows.reason == "used"].reset_index(drop=True)
    if len(used) < len(names) + MIN_EXTRA_ROWS:
        raise ValueError(f"{len(used)} usable rows for {len(names)} parameters (after exclusions); at least "
                         f"{len(names) + MIN_EXTRA_ROWS} are needed. Rows by reason: "
                         f"{rows.reason.value_counts().to_dict()}")

    def predict_rows(theta, scale=None, keys=None):
        parts = []
        current = values(theta)
        for period in periods:
            prepared = workspace.prepare(current, period)
            parts.append(ex.predict(attributions[period.year], prepared.monthly, scale, factors_of(current)))
        frame = pd.concat(parts, ignore_index=True).set_index(["series_id", "period_id"])
        keys = list(zip(used.series_id, used.period)) if keys is None else keys
        return frame.predicted_kWh.reindex(keys).to_numpy(dtype=float)

    # drop rows that do not depend on the parameters at the start (zero Jacobian row)
    problem = est.Problem(names=names, low=low, high=high, observed=used.measured_kWh.to_numpy(dtype=float),
                          series=used.series_id.to_numpy(), predict=predict_rows, weighting=bridge["weighting"],
                          relative_sd=bridge["relative_meter_sd"], prior_mean=prior_mean, prior_sd=prior_sd)
    base_prediction = predict_rows(start)
    J0 = est.jacobian(problem, np.clip(start, low, high), base_prediction)
    scale = np.maximum(np.abs(base_prediction), 1.0)
    independent = np.all(np.abs(J0) * problem.span[None, :] <= 1e-9 * scale[:, None], axis=1)
    if independent.any():
        index = used.index[independent]
        rows.loc[rows.set_index(["series_id", "period"]).index.isin(
            list(zip(used.loc[index].series_id, used.loc[index].period))), "reason"] = "independent_of_parameters"
        used = used[~independent].reset_index(drop=True)
        problem.observed = used.measured_kWh.to_numpy(dtype=float)
        problem.series = used.series_id.to_numpy()
    if bridge["target"] == "inverse_artifact":
        return _coefficient_target(config, folder, periods, workspace, attributions, names, low, high, start,
                                   values, factors_of, main_id, columns, rows, used, verification, identity,
                                   representation, engine_monthly, runs, building_id, reference_epw, reference_year)
    solution = est.solve(problem, start, bridge["max_iterations"])
    theta = solution["theta"]
    result = est.uncertainty(problem, theta, solution["predicted"])
    covariance_choice = _choose_covariance(bridge["covariance"], problem, result, solution["predicted"])
    if covariance_choice["method"] == "robust":
        result = est.with_covariance(result, np.array(covariance_choice["robust"]))

    # ---- Type B: meter (generation) efficiency on metered, non-useful series ----
    useful_columns = {f"{p}_kWh" for p in ex.PATHS}
    type_b = {}
    s = bridge["meter_efficiency_relative_sd"]
    if "heating_generation_scale" in names:
        type_b = dict(status="replaced", note="heating_generation_scale is calibrated: its uncertainty is in the "
                                              "posterior, so the meter-efficiency Type B term is not added")
    elif s > 0:
        moved = []
        for factor in (1.0 - s, 1.0 + s):
            scaled = {sid: factor for sid, column in columns.items() if column not in useful_columns}
            scaled_problem = est.Problem(names=names, low=low, high=high, observed=problem.observed,
                                         series=problem.series, predict=lambda t, f=scaled: predict_rows(t, f),
                                         weighting=problem.weighting, relative_sd=problem.relative_sd,
                                         prior_mean=prior_mean, prior_sd=prior_sd)
            moved.append(est.solve(scaled_problem, theta, bridge["max_iterations"])["theta"])
        half = np.abs(moved[1] - moved[0]) / 2.0
        type_b = dict(relative_sd=s, half_range=dict(zip(names, half.tolist())),
                      low_efficiency_estimate=dict(zip(names, moved[1].tolist())),
                      high_efficiency_estimate=dict(zip(names, moved[0].tolist())),
                      combined_standard_uncertainty=dict(zip(names, np.sqrt(result["sd"] ** 2 + half ** 2).tolist())),
                      note="the heating-path coefficients scaled by (1 -/+ s) on every metered series that is not "
                           "a useful-heat sub-meter; lower meter coefficients mean a higher generation efficiency")

    # ---- priors: posterior report, allocation within groups, and the data-only estimate ----
    groups = ex.check_parameters(config["parameters"])
    posterior, allocation, data_only = {}, {}, None
    if problem.has_priors:
        posterior = pr.posterior_report(config["parameters"], theta, result["sd"])
        reference = workspace.prepare(values(theta), periods[0])

        def derivative(name, quantity):
            i = names.index(name)
            step = problem.jacobian_step * problem.span[i]
            moved = theta.copy()
            moved[i] = moved[i] + step if moved[i] + step <= high[i] else moved[i] - step
            other = workspace.prepare(values(moved), periods[0])
            return (ex.lumped(other)[quantity] - ex.lumped(reference)[quantity]) / (moved[i] - theta[i])
        allocation = pr.allocation(config["parameters"], groups, theta, derivative)
        subset = [names.index(item["name"]) for item in ex.data_only_parameters(config["parameters"])]

        def predict_subset(t_sub):
            full = start.copy()
            full[subset] = t_sub
            return predict_rows(full)
        sub_problem = est.Problem(names=[names[i] for i in subset], low=low[subset], high=high[subset],
                                  observed=problem.observed, series=problem.series, predict=predict_subset,
                                  weighting=problem.weighting, relative_sd=problem.relative_sd)
        sub_solution = est.solve(sub_problem, start[subset], bridge["max_iterations"])
        sub_result = est.uncertainty(sub_problem, sub_solution["theta"], sub_solution["predicted"])
        data_only = dict(parameters=sub_problem.names,
                         fixed_at_start={names[i]: float(start[i]) for i in range(len(names)) if i not in subset},
                         estimate=dict(zip(sub_problem.names, sub_solution["theta"].tolist())),
                         standard_error=dict(zip(sub_problem.names, sub_result["sd"].tolist())),
                         correlation=np.nan_to_num(sub_result["correlation"], nan=0.0).tolist(),
                         stop_reason=sub_solution["stop_reason"],
                         note="without priors, one parameter per group (the first listed), the others at their "
                              "start values: the effect of the priors is the difference to estimate.json")
        _json(folder / "estimate_data_only.json", data_only)

    # ---- B4: indirect inference for engines that differ from the bridge algebra ----
    consistency = None
    if bridge["consistency_active"]:
        model_label = cal._model(config)
        keys = list(zip(used.series_id, used.period))

        def simulate(t, tag):
            parts = []
            for period in periods:
                weather = dict(weather_epw=str(period.epw), calendar_year=period.year)
                run = ex.energy_run(config["setup"], dict(values(t), **weather),
                                    folder / "indirect" / f"{tag}_{period.year}", config["engine"], config["model"],
                                    config["diagnostics"])
                table = ex.run_rows(run, building_id, model_label, config["representation"])
                for sid, column in columns.items():
                    parts.append(pd.DataFrame(dict(series_id=sid, period_id=table.period_id,
                                                   value=table[column].to_numpy(dtype=float))))
            frame = pd.concat(parts, ignore_index=True).set_index(["series_id", "period_id"])
            return frame.value.reindex(keys).to_numpy(dtype=float)
        reserve = len(periods) + 1 + bridge["reference_runs"]   # final per-period runs, reference run, B6 runs
        b4 = ind.run(problem, theta, result["covariance"], result["weights"], simulate, len(periods),
                     config["budget"] - runs - reserve, bridge["consistency_iterations"], bridge["max_iterations"])
        runs += b4["runs"]
        theta_auxiliary = theta
        theta = b4["theta"]
        covariance = b4["covariance"]
        sd = np.sqrt(np.maximum(np.diag(covariance), 0.0))
        with np.errstate(invalid="ignore", divide="ignore"):
            correlation = covariance / np.outer(sd, sd)
        eigenvalues, eigenvectors = np.linalg.eigh(covariance)
        result = dict(result, covariance=covariance, sd=sd, correlation=correlation,
                      marginal_half_width=result["t_quantile"] * sd,
                      joint_half_axes=np.sqrt(np.maximum(eigenvalues, 0.0) * len(names) * result["f_quantile"]),
                      joint_directions=eigenvectors)
        identity_shift = float(np.max(np.abs(theta - theta_auxiliary) / problem.span))
        if b4["binding"] is not None and isinstance(type_b, dict) and "low_efficiency_estimate" in type_b:
            low_b = np.array([type_b["low_efficiency_estimate"][n] for n in names])
            high_b = np.array([type_b["high_efficiency_estimate"][n] for n in names])
            mapped = np.abs(np.linalg.solve(b4["binding"], high_b - low_b)) / 2.0
            type_b = dict(type_b, half_range_structural=dict(zip(names, mapped.tolist())),
                          note_structural="half-range mapped through the binding matrix: B^-1 (theta_high - theta_low)/2")
        consistency = dict(engine=config["engine"], model=config["model"], stop_reason=b4["stop_reason"],
                           auxiliary_estimate=dict(zip(names, theta_auxiliary.tolist())),
                           structural_estimate=dict(zip(names, theta.tolist())),
                           change_relative_to_bounds=identity_shift,
                           binding_matrix=None if b4["binding"] is None else b4["binding"].tolist(),
                           binding_status=b4["binding_status"], at_bound=b4["at_bound"],
                           covariance_auxiliary=b4["covariance_auxiliary"].tolist(), covariance=covariance.tolist(),
                           engine_runs=b4["runs"], iterations=b4["history"],
                           note="theta solves g(E_engine(theta)) = g(E_measured) with g the bridge estimator; "
                                "Cov = B^-1 Cov_aux B^-T")
        pd.DataFrame(b4["history"]).to_csv(folder / "consistency_iterations.csv", index=False)
        _json(folder / "consistency.json", consistency)

    # ---- prediction rows, lumped values, checks ----
    final = {p.year: workspace.prepare(values(theta), p) for p in periods}
    lumped = {year: ex.lumped(prep) for year, prep in final.items()}
    predicted_all = pd.concat([ex.predict(attributions[y], final[y].monthly, factors=factors_of(values(theta)))
                               .assign(year=y) for y in final], ignore_index=True).set_index(["series_id", "period_id"])
    rows["predicted_kWh"] = predicted_all.predicted_kWh.reindex(list(zip(rows.series_id, rows.period))).to_numpy()
    rows["residual_kWh"] = rows.measured_kWh - rows.predicted_kWh
    weights = pd.Series(result["weights"], index=pd.MultiIndex.from_arrays([used.series_id, used.period]))
    rows["standardised_residual"] = [
        (r.residual_kWh * math.sqrt(weights[(r.series_id, r.period)])) if (r.series_id, r.period) in weights.index
        else math.nan for r in rows.itertuples()]
    excluded = []
    per_series_sd = {sid: 1.0 / math.sqrt(weights[weights.index.get_level_values(0) == sid].iloc[0])
                     for sid in used.series_id.unique()}
    for r in rows[rows.reason == "partial_operation"].itertuples():
        sd = per_series_sd.get(r.series_id)
        if sd and math.isfinite(r.residual_kWh) and abs(r.residual_kWh) > 3 * sd:
            excluded.append(dict(code="excluded_month_residual", series=r.series_id, period=r.period,
                                 value=float(r.residual_kWh / sd),
                                 message="an excluded partial-operation month misses by more than 3 s "
                                         "(dynamic start-up or schedule)"))
    excluded += _excluded_month_misfit(rows, problem)
    gains = np.nanmean([v["useful_gains_W_m2"] for v in lumped.values() if v["useful_gains_W_m2"] is not None]) \
        if any(v["useful_gains_W_m2"] is not None for v in lumped.values()) else None
    warnings = est.checks(problem, theta, solution["predicted"], result,
                          setpoint_index=names.index("heating_setpoint_C") if "heating_setpoint_C" in names else None,
                          gains_W_m2=gains, no_zone_heating=used.no_zone_heating.to_numpy(dtype=bool),
                          excluded_residuals=excluded)
    if any(p.kind == "monthly_mean" for p in periods):
        warnings.append(dict(code="weather_approximation", periods=[p.year for p in periods if p.kind == "monthly_mean"],
                             message="monthly mean temperatures only: solar, wind and humidity from the reference "
                                     "year (shifted reference EPW)"))
    share = est.information_share(result["jacobian"], result["weights"], used.no_zone_heating.to_numpy(dtype=bool))
    closed_form = _closed_form(names, columns, main_id, used, attributions, final, theta, workspace, periods)

    # ---- engine runs at the estimate: identity, training and holdout scores, model form; reference run ----
    tail = _engine_runs(config, folder, periods, values(theta), columns, building_id, engine_monthly,
                        predicted_all, rows, main_id)
    runs += tail["runs"]
    reference, training, holdout_report, engine_identity = (tail["reference"], tail["training"], tail["holdout"],
                                                            tail["engine_identity"])
    model_form = tail["model_form"]
    if model_form["flags"]:
        warnings.extend(model_form["flags"])
    warnings += consistency_warnings(consistency)
    holdout_band = _holdout_band(rows, tail["frame"], result, problem, predict_rows, theta, per_series_sd)
    _json(folder / "holdout_band.json", holdout_band)
    if holdout_band["status"] == "inconsistent":
        warnings.append(dict(code="holdout_outside_prediction_band", value=holdout_band["p_value"],
                             message="the holdout months lie outside the 95 % prediction band of the calibrated "
                                     "model (chi-square p < 0.05)"))

    # ---- B6: reference-year result, band and cross-check ----
    band = rf.reference_band(
        config=config, folder=folder, workspace=workspace, names=names, low=low, high=high, theta=theta,
        covariance=result["covariance"], t_quantile=result["t_quantile"], dof=result["dof"], type_b=type_b,
        consistency=consistency, binding=None if consistency is None else consistency["binding_matrix"],
        columns=columns, main_id=main_id, building_id=building_id, reference_run=reference,
        reference_epw=reference_epw, reference_year=reference_year, engine_monthly=engine_monthly,
        model_label=cal._model(config), flags=_model_form_codes(warnings), periods=periods)
    runs += band["runs"]
    if band["check"]["status"] == "inconsistent":
        warnings.append(dict(code="reference_check_inconsistent", value=band["check"]["relative_difference"],
                             message="the inverse model's normalised annual result differs from the calibrated "
                                     "simulation by more than the combined 95 % limit"))

    # ---- outputs ----
    rows.to_csv(folder / "rows.csv", index=False)
    pd.DataFrame(problem.history).to_csv(folder / "iterations.csv", index=False)
    estimate = dict(
        parameters=names, estimate=dict(zip(names, theta.tolist())), standard_error=dict(zip(names, result["sd"].tolist())),
        covariance=result["covariance"].tolist(), correlation=np.nan_to_num(result["correlation"], nan=0.0).tolist(),
        dof=result["dof"], rows=result["rows"], residual_variance_kWh2=result["residual_variance"],
        weighting=problem.weighting, relative_meter_sd=problem.relative_sd,
        covariance_method=covariance_choice["method"],
        covariance_alternatives=dict(
            model=dict(standard_error=dict(zip(names, np.sqrt(np.maximum(np.diag(covariance_choice["model"]), 0.0)).tolist())),
                       covariance=covariance_choice["model"]),
            robust=dict(standard_error=dict(zip(names, np.sqrt(np.maximum(np.diag(covariance_choice["robust"]), 0.0)).tolist())),
                        covariance=covariance_choice["robust"]),
            note=covariance_choice["note"] + ("; after the consistency step the covariance is B^-1 C B^-T of the "
                                               "chosen one" if consistency is not None else "")),
        marginal_95=dict(zip(names, [[float(theta[i] - result["marginal_half_width"][i]),
                                      float(theta[i] + result["marginal_half_width"][i])] for i in range(len(names))])),
        joint_95=dict(f_quantile=result["f_quantile"], half_axes=result["joint_half_axes"].tolist(),
                      directions=result["joint_directions"].tolist(),
                      definition="(t - t^)' C^-1 (t - t^) <= P F(0.95; P, dof)"),
        t_quantile=result["t_quantile"], condition_number=result["condition_number"],
        chi2=result["chi2"], information_share_no_zone_heating=dict(zip(names, share.tolist())),
        stop_reason=solution["stop_reason"], iterations=solution["iterations"], start=dict(zip(names, start.tolist())),
        type_b_meter_efficiency=type_b, closed_form_check=closed_form, preparations=workspace.preparations,
        consistency=None if consistency is None else {k: consistency[k] for k in (
            "engine", "stop_reason", "auxiliary_estimate", "structural_estimate", "binding_status", "at_bound",
            "engine_runs")},
        model_form=dict(flags=[f["code"] for f in model_form["flags"]], file="model_form.csv"),
        priors=dict(used=problem.has_priors, posterior=posterior, allocation=allocation,
                    data_only_estimate="estimate_data_only.json" if data_only else None,
                    note="MAP within the bounds; posterior covariance (J'WJ + diag(1/sd^2))^-1; intervals use the "
                         "same t and F quantiles as without priors" if problem.has_priors else "no priors"))
    _json(folder / "estimate.json", estimate)
    _json(folder / "lumped.json", lumped)
    _json(folder / "checks.json", warnings)
    _json(folder / "periods.json", dict(reference_epw=str(reference_epw), reference_year=reference_year,
                                        periods=[dict(year=p.year, kind=p.kind, source=str(p.source), epw=str(p.epw),
                                                      shift=p.report or None) for p in periods]))
    _json(folder / "verification.json", dict(attribution_verification=verification,
                                             bridge_vs_monthly_ss_paths=identity,
                                             engine_vs_bridge_main_series=engine_identity))
    candidate = dict(candidate_id="bridge_final", **values(theta), train_months=training["months"],
                     train_cv_rmse_pct=training["cv_rmse_pct"], train_nmbe_pct=training["nmbe_pct"],
                     run=str(reference))
    details = dict(stop_reason=solution["stop_reason"], estimate=estimate["estimate"],
                   standard_error=estimate["standard_error"], correlation=estimate["correlation"],
                   joint_95=estimate["joint_95"], type_b_meter_efficiency=type_b,
                   warnings=[w["code"] for w in warnings],
                   rows_by_reason={str(k): int(v) for k, v in rows.reason.value_counts().items()},
                   series={sid: columns[sid] for sid in columns}, periods=[p.year for p in periods],
                   representation_of_attribution=representation, forward_runs=runs,
                   preparations=workspace.preparations, priors_used=problem.has_priors,
                   data_only_estimate=data_only["estimate"] if data_only else None,
                   consistency=None if consistency is None else consistency["stop_reason"],
                   reference=_reference_summary(band, main_id), holdout_band=holdout_band["status"],
                   covariance_method=covariance_choice["method"], _holdout=holdout_report)
    return [candidate], details


def consistency_warnings(consistency: dict | None) -> list[dict]:
    """D4: an unidentified fixed point (at a bound, or no binding matrix) against a step that only ran out of
    iterations or budget while still moving."""
    if consistency is None:
        return []
    stop, binding = consistency["stop_reason"], consistency["binding_status"]
    if stop == "at_bound" or binding != "computed":
        return [dict(code="consistency_unreliable", stop_reason=stop, binding_status=binding,
                     at_bound=consistency.get("at_bound", []),
                     message="the consistency step did not reach an interior fixed point with a computed binding "
                             "matrix; the estimate and its covariance are not reliable. Give the parameters at the "
                             "bound a prior, or widen their bounds")]
    if stop != "converged":
        history = consistency.get("iterations") or []
        last = history[-1].get("max_gap_in_sd") if history else None
        return [dict(code="consistency_not_converged", stop_reason=stop, value=last,
                     message="the consistency step stopped at its iteration or run limit while the gap was still "
                             "above the stop rule (value: last gap in auxiliary standard errors); raise "
                             "bridge.consistency_iterations or the budget")]
    return []


def _solar_thermal(run: Path, building_id: str) -> dict:
    from dt_prototype.common.json_io import load_json
    try:
        return load_json(run / "energy_config_resolved.json")["buildings"][str(building_id)].get("solar_thermal") or {}
    except (KeyError, OSError, ValueError):
        return {}


def _choose_covariance(setting: str, problem, result: dict, predicted: np.ndarray) -> dict:
    """D1: the model covariance and the HC3 sandwich; ``auto`` takes the sandwich for OLS without priors."""
    model = np.asarray(result["covariance"], float)
    robust = est.robust_covariance(result, problem.observed - predicted)
    method = setting
    if setting == "auto":
        method = "robust" if problem.weighting == "ols" and not problem.has_priors else "model"
    note = ("robust: HC3 sandwich, no noise model; model: (J'WJ)^-1 with the weighting's variances"
            + (" and the prior information" if problem.has_priors else ""))
    return dict(method=method, model=model.tolist(), robust=robust.tolist(), note=note)


def _excluded_month_misfit(rows: pd.DataFrame, problem) -> list[dict]:
    """D3: months excluded because they do not depend on the parameters must still fit the meter.

    Relative residuals of those months against the meter's relative noise sigma: stated for
    wls_relative; otherwise the pooled residual variance of the used months over their mean squared
    prediction (dominated by the large months, which the parameters fit, so a misfit shared by the
    small months does not inflate it), at least 2 %. A month beyond 5 sigma, or a mean beyond
    5 sigma / sqrt(n), is flagged. Thresholds from the five-building verification: about 1 % false
    flags in 200 noisy runs with correct inputs; misfits of about 5 % and more are flagged, misfits
    at the level of the meter noise are not separable. A wrong fixed input (for example the AHU
    flow) shows here.
    """
    measured = rows.measured_kWh.notna() & (rows.predicted_kWh.abs() >= 1.0)
    excluded = rows[measured & (rows.reason == "independent_of_parameters")]
    if excluded.empty:
        return []
    out = []
    for sid, part in excluded.groupby("series_id"):
        if problem.weighting == "wls_relative":
            sigma = float(problem.relative_sd)
        else:
            used = rows[measured & (rows.reason == "used") & (rows.series_id == sid)]
            if len(used) < 2:
                continue
            dof = max(len(used) - len(problem.names), 1)
            sigma = float(np.sqrt(np.sum(used.residual_kWh ** 2) / dof) / np.sqrt(np.mean(used.predicted_kWh ** 2)))
        sigma = max(sigma, EXCLUDED_NOISE_FLOOR)
        r = (part.residual_kWh / part.predicted_kWh.abs()).to_numpy(dtype=float)
        z_mean = float(abs(r.mean()) * math.sqrt(len(r)) / sigma)
        worst = float(np.abs(r).max())
        if worst > EXCLUDED_LIMIT * sigma or z_mean > EXCLUDED_LIMIT:
            out.append(dict(code="excluded_month_misfit", series=sid, months=sorted(part.period),
                            mean_relative_residual=float(r.mean()), max_abs_relative_residual=worst,
                            relative_noise=sigma, value=z_mean,
                            message="months that do not depend on the calibrated parameters miss the meter "
                                    "(a wrong fixed input, for example the AHU flow, or model form)"))
    return out


def _holdout_band(rows: pd.DataFrame, engine_frame: pd.DataFrame, result: dict, problem, predict_rows, theta,
                  per_series_sd: dict) -> dict:
    """D2: the holdout months against the 95 % prediction band (parameters and meter noise)."""
    part = rows[(rows.reason == "holdout") & rows.measured_kWh.notna()]
    if part.empty:
        return dict(status="no_holdout")
    keys = list(zip(part.series_id, part.period))
    base = predict_rows(theta, keys=keys)
    columns = []
    for i in range(len(theta)):
        step = problem.jacobian_step * problem.span[i]
        if theta[i] + step > problem.high[i]:
            step = -step
        moved = np.array(theta, float).copy()
        moved[i] += step
        columns.append((predict_rows(moved, keys=keys) - base) / step)
    J = np.column_stack(columns)
    var_parameters = np.einsum("ij,jk,ik->i", J, np.asarray(result["covariance"], float), J)
    engine = engine_frame.set_index(["series_id", "period"]).engine_kWh.reindex(keys).to_numpy(dtype=float)
    if problem.weighting == "wls_relative":
        var_noise = (problem.relative_sd * np.abs(engine)) ** 2
    else:
        var_noise = np.array([per_series_sd.get(sid, math.nan) ** 2 for sid, _ in keys])
    # a noise-free fit leaves no residual variance: the meter is never read better than 0.1 %
    sd = np.maximum(np.sqrt(np.maximum(var_parameters, 0.0) + var_noise), HOLDOUT_SD_FLOOR * np.abs(engine))
    measured = part.measured_kWh.to_numpy(dtype=float)
    z = (measured - engine) / sd
    t = result["t_quantile"]
    statistic = float(np.nansum(z ** 2))
    p_value = est.chi2_sf(statistic, int(np.isfinite(z).sum()))
    months = [dict(series_id=sid, period=period, measured_kWh=float(m), predicted_kWh=float(e), sd_kWh=float(s),
                   z=float(zz), band_95_kWh=[float(e - t * s), float(e + t * s)], within_95=bool(abs(zz) <= t))
              for (sid, period), m, e, s, zz in zip(keys, measured, engine, sd, z)]
    return dict(status="consistent" if p_value >= 0.05 else "inconsistent", p_value=p_value, chi2=statistic,
                months=months, t_quantile=t,
                definition="prediction sd^2 = J Cov J' + meter noise (the series' residual variance, or "
                           "(sigma_rel * predicted)^2), at least 0.1 % of the prediction; consistent if sum z^2 is "
                           "below chi2(0.95; n)",
                note="the Guideline 14 holdout limits stay in holdout.json; with few holdout months and p = 1 "
                     "they reject a correct model often (the five-building verification: 26 % at 3 % noise). "
                     "Sensitivity from the bridge algebra")


def _model_label(config: dict) -> str:
    from dt_prototype import calibration as cal
    return cal._model(config)


def _model_form_codes(warnings: list[dict]) -> list[str]:
    return sorted({w["code"] for w in warnings if w["code"] in ("excluded_month_residual", "excluded_month_misfit")
                   or w["code"].startswith("engine_")})


def _reference_summary(band: dict, main_id: str) -> dict:
    annual = band["annual"]["annual"]
    return dict(meter_kWh=annual[main_id]["value_kWh"], meter_combined_95_kWh=annual[main_id]["combined_95_kWh"],
                useful_heating_kWh=annual["useful_heating_kWh"]["value_kWh"],
                useful_heating_combined_95_kWh=annual["useful_heating_kWh"]["combined_95_kWh"],
                check=band["check"]["status"], engine_runs=band["runs"])


def _engine_runs(config, folder, periods, current, columns, building_id, engine_monthly, predicted_all, rows,
                 main_id) -> dict:
    """Engine runs at the estimate: identity (monthly engines), training and holdout scores, model form."""
    from dt_prototype import calibration as cal
    from dt_prototype.postprocessing.mv_statistics import lag1_autocorrelation
    model_label = cal._model(config)
    tables, engine_identity, engine_values, runs = [], {}, [], 0
    for period in periods:
        weather = dict(weather_epw=str(period.epw), calendar_year=period.year)
        run = ex.energy_run(config["setup"], dict(current, **weather), folder / "runs" / str(period.year),
                            config["engine"], config["model"], config["diagnostics"])
        runs += 1
        table = cal._aligned(config, run)
        tables.append(table[table.period.str[:4] == str(period.year)])
        engine_rows = ex.run_rows(run, building_id, model_label, config["representation"])
        for sid, column in columns.items():
            engine_values.append(pd.DataFrame(dict(series_id=sid, period=engine_rows.period_id,
                                                   engine_kWh=engine_rows[column].to_numpy(dtype=float))))
        if engine_monthly:
            sim = table.set_index("period").simulated_kWh
            mine = predicted_all.loc[main_id].predicted_kWh
            months = [m for m in period.months if m in sim.index]
            diff = float(np.max(np.abs(sim.reindex(months).to_numpy() - mine.reindex(months).to_numpy())
                                / np.maximum(np.abs(sim.reindex(months).to_numpy()), 1.0)))
            engine_identity[period.year] = diff
            if diff > 1e-6:
                raise RuntimeError(f"engine {config['engine']} differs from the bridge prediction by {diff:.3g} in "
                                   f"{period.year}; the bridge algebra does not represent this case")
    reference = ex.energy_run(config["setup"], current, folder / "runs" / "reference",
                              config["engine"], config["model"], config["diagnostics"])
    runs += 1
    aligned = pd.concat(tables, ignore_index=True)
    train, test = cal.split_months(aligned, config["holdout"])
    # model form: engine against the measured data and against the bridge (auxiliary) prediction
    frame = rows.merge(pd.concat(engine_values, ignore_index=True), on=["series_id", "period"], how="left")
    with np.errstate(invalid="ignore", divide="ignore"):
        root_weight = (frame.standardised_residual / frame.residual_kWh).abs()
        frame["engine_residual_kWh"] = frame.measured_kWh - frame.engine_kWh
        frame["engine_standardised_residual"] = frame.engine_residual_kWh * root_weight
        frame["engine_vs_bridge_relative"] = (frame.engine_kWh - frame.predicted_kWh) / frame.predicted_kWh.abs().clip(lower=1.0)
    frame.to_csv(folder / "model_form.csv", index=False)
    flags = []
    measured = frame[frame.reason.isin(["used", "partial_operation"])]
    differs = measured[measured.engine_vs_bridge_relative.abs() > 0.05]
    if not engine_monthly and len(differs):
        flags.append(dict(code="engine_differs_from_bridge", months=sorted(set(differs.period)),
                          message="months where the engine and the bridge prediction differ by more than 5 %"))
    used = frame[frame.reason == "used"]
    if (used.engine_standardised_residual.abs() > 3).any():
        flags.append(dict(code="engine_large_residual", months=sorted(set(used[used.engine_standardised_residual.abs() > 3].period)),
                          message="the engine at the estimate misses measured months by more than 3 s (model form)"))
    for sid, part in used.groupby("series_id"):
        if len(part) >= 3:
            rho = lag1_autocorrelation(part.engine_residual_kWh.to_numpy())
            if np.isfinite(rho) and rho > 0.5:
                flags.append(dict(code="engine_residual_autocorrelation", series=sid, value=float(rho),
                                  message="structured engine residuals (lag-1 autocorrelation above 0.5)"))
    return dict(runs=runs, reference=reference, frame=frame, training=cal.scores(train),
                holdout=cal.score_tables(config, train, test),
                engine_identity=engine_identity, model_form=dict(flags=flags))


def _coefficient_target(config, folder, periods, workspace, attributions, names, low, high, start, values,
                        factors_of, main_id, columns, rows, used, verification, identity, representation,
                        engine_monthly, runs, building_id, reference_epw, reference_year):
    """B5: match the coefficients of a 5p_monthly artifact through the same 5P fitted to the bridge prediction."""
    from . import coefficients as co
    bridge = config["bridge"]
    loaded = co.load_artifact(bridge["inverse_artifact"], main_id)
    design = loaded["design"]
    years = {p.year: p for p in periods}
    missing = sorted({m for m in design.period if int(m[:4]) not in years})
    if missing:
        raise ValueError(f"the artifact's training months {missing} are outside the periods {sorted(years)}")
    step = float(loaded["fit_options"].get("change_point_step_C", 0.5))
    active = co.active_features(loaded["parameters"], len(names))
    target = np.array([loaded["parameters"][f] for f in active], float)

    def predict_design(t):
        current = values(t)
        parts = []
        for year in sorted({int(m[:4]) for m in design.period}):
            prepared = workspace.prepare(current, years[year])
            parts.append(ex.predict(attributions[year], prepared.monthly, factors=factors_of(current)))
        frame = pd.concat(parts, ignore_index=True)
        frame = frame[frame.series_id == main_id].set_index("period_id").predicted_kWh
        return frame.reindex(design.period).to_numpy(dtype=float)
    analytic = dict(status="not_applicable", reason="the analytic start covers (infiltration_ach, heating_setpoint_C)")
    begin = start.copy()
    if set(names) == {"infiltration_ach", "heating_setpoint_C"}:
        prepared = {year: workspace.prepare(values(start), years[year]) for year in sorted({int(m[:4]) for m in design.period})}
        probe = dict(values(start))
        probe["infiltration_ach"] += 0.1
        first_year = next(iter(prepared))
        h0 = float(prepared[first_year].rows.groupby("zone_id").H_heating_W_K.max().sum())
        h1 = float(workspace.prepare(probe, years[first_year]).rows.groupby("zone_id").H_heating_W_K.max().sum())
        analytic = co.analytic_start(prepared, attributions, loaded["parameters"], design, values(start), (h1 - h0) / 0.1)
        if analytic["status"] == "ok":
            candidate = np.array([analytic[n] for n in names])
            if np.all((candidate >= low) & (candidate <= high)):
                begin = candidate
    solution = co.solve(predict_design, target, active, loaded["parameters"], design, begin, low, high,
                        bridge["max_iterations"])
    theta = solution["theta"]
    final = {p.year: workspace.prepare(values(theta), p) for p in periods}
    predicted_all = pd.concat([ex.predict(attributions[y], final[y].monthly, factors=factors_of(values(theta)))
                               .assign(year=y) for y in final], ignore_index=True).set_index(["series_id", "period_id"])
    rows["predicted_kWh"] = predicted_all.predicted_kWh.reindex(list(zip(rows.series_id, rows.period))).to_numpy()
    rows["residual_kWh"] = rows.measured_kWh - rows.predicted_kWh
    rows["standardised_residual"] = math.nan
    tail = _engine_runs(config, folder, periods, values(theta), columns, building_id, engine_monthly, predicted_all,
                        rows, main_id)
    runs += tail["runs"]
    band = rf.reference_band(
        config=config, folder=folder, workspace=workspace, names=names, low=low, high=high, theta=theta,
        covariance=None, t_quantile=None, dof=None, type_b={}, consistency=None, binding=None, columns=columns,
        main_id=main_id, building_id=building_id, reference_run=tail["reference"], reference_epw=reference_epw,
        reference_year=reference_year, engine_monthly=engine_monthly, model_label=_model_label(config),
        flags=_model_form_codes(tail["model_form"]["flags"]), periods=periods)
    rows.to_csv(folder / "rows.csv", index=False)
    pd.DataFrame(solution["history"]).to_csv(folder / "iterations.csv", index=False)
    estimate = dict(method="coefficient_bridge", parameters=names, estimate=dict(zip(names, theta.tolist())),
                    standard_error=None, uncertainty="not available: the 5p_monthly artifact carries no coefficient "
                                                     "covariance",
                    artifact=loaded["artifact"], features=active, target=dict(zip(active, target.tolist())),
                    simulated_features=dict(zip(active, solution["features"].tolist())),
                    scaled_mismatch=dict(zip(active, solution["mismatch_scaled"])),
                    change_point_step_C=step,
                    auxiliary_model="5P regression on the artifact's training months and temperatures with its "
                                    "change points held fixed",
                    change_points=dict(heating_C=loaded["parameters"]["heating_change_point_C"],
                                       cooling_C=loaded["parameters"]["cooling_change_point_C"]),
                    analytic_start=analytic, start=dict(zip(names, begin.tolist())),
                    stop_reason=solution["stop_reason"], iterations=len(solution["history"]),
                    preparations=workspace.preparations)
    warnings = []
    if step > 0.1:
        warnings.append(dict(code="coarse_change_point", value=step,
                             message=f"the artifact's change points come from a {step} C grid; they are held fixed, "
                                     f"so the estimate stays consistent but is less precise than with a finer grid"))
    warnings += tail["model_form"]["flags"]
    _json(folder / "holdout_band.json", dict(status="not_available",
                                             reason="the coefficient bridge has no covariance (the 5p_monthly "
                                                    "artifact carries none)"))
    if band["check"]["status"] == "inconsistent":
        warnings.append(dict(code="reference_check_inconsistent", value=band["check"]["relative_difference"],
                             message="the inverse model's normalised annual result differs from the calibrated "
                                     "simulation by more than the 95 % limit"))
    _json(folder / "estimate.json", estimate)
    _json(folder / "checks.json", warnings)
    _json(folder / "lumped.json", {year: ex.lumped(prep) for year, prep in final.items()})
    _json(folder / "periods.json", dict(reference_epw=str(reference_epw), reference_year=reference_year,
                                        periods=[dict(year=p.year, kind=p.kind, source=str(p.source), epw=str(p.epw),
                                                      shift=p.report or None) for p in periods]))
    _json(folder / "verification.json", dict(attribution_verification=verification, bridge_vs_monthly_ss_paths=identity,
                                             engine_vs_bridge_main_series=tail["engine_identity"]))
    candidate = dict(candidate_id="bridge_final", **values(theta), train_months=tail["training"]["months"],
                     train_cv_rmse_pct=tail["training"]["cv_rmse_pct"], train_nmbe_pct=tail["training"]["nmbe_pct"],
                     run=str(tail["reference"]))
    details = dict(method="coefficient_bridge", stop_reason=solution["stop_reason"], estimate=estimate["estimate"],
                   uncertainty=estimate["uncertainty"], warnings=[w["code"] for w in warnings],
                   series={sid: columns[sid] for sid in columns}, periods=[p.year for p in periods],
                   representation_of_attribution=representation, forward_runs=runs,
                   preparations=workspace.preparations, reference=_reference_summary(band, main_id),
                   _holdout=tail["holdout"])
    return [candidate], details


def _closed_form(names, columns, main_id, used, attributions, final, theta, workspace, periods) -> dict:
    """Linear regression in (H*theta_h, H) for the (infiltration, set point) pair (cross-check of B2).

    Response per used month with zone heating: (E - b - a_ahu Q_ahu - a_cool Q_cool)/a_zone * 1000/hours
    + eta G - o, with the AHU and cooling energy and the known terms taken at the estimate (Vesterberg's
    'Model 2' form); regressors f and -f Te, so the coefficients are H*theta_h and H.
    """
    if set(names) != {"infiltration_ach", "heating_setpoint_C"} or len(columns) != 1:
        return dict(status="not_applicable", reason="needs exactly infiltration_ach and heating_setpoint_C on one series")
    n_i, s_i = names.index("infiltration_ach"), names.index("heating_setpoint_C")
    ys, fs, temps = [], [], []
    full = float(final[periods[0].year].rows.groupby("zone_id").H_heating_W_K.max().sum())
    for period in periods:
        rows = final[period.year].rows
        table = attributions[period.year].set_index("period_id")
        for month in used[used.year == period.year].period.tolist():
            part = rows[rows.period_id == month]
            coeff = table.loc[month]
            if part.zone_heating_kWh.sum() <= 0 or coeff.a_zone_heating <= 0 or (part.zone_heating_kWh <= 0).any():
                continue
            hours = 24.0 * float(part.days.iloc[0])
            energy = float(used[(used.year == period.year) & (used.period == month)].measured_kWh.iloc[0])
            known = (float(coeff.b) + coeff.a_dhw * coeff.q_dhw + coeff.a_ahu_heating * part.ahu_heating_kWh.sum()
                     + coeff.a_zone_cooling * part.zone_cooling_kWh.sum() + coeff.a_ahu_cooling * part.ahu_cooling_kWh.sum())
            q = (energy - known) / float(coeff.a_zone_heating) * 1000.0 / hours
            ys.append(q + float((part.eta_heating * part.gains_W - part.heating_offset_W).sum()))
            fs.append(float(part.H_heating_W_K.sum()) / full)
            temps.append(float(part.outdoor_temp_C.iloc[0]))
    if len(ys) < 3:
        return dict(status="not_applicable", reason="fewer than three used months with zone heating in every zone")
    X = np.column_stack([np.array(fs), -np.array(fs) * np.array(temps)])
    a = np.linalg.lstsq(X, np.array(ys), rcond=None)[0]
    h_hat, theta_h = a[1], a[0] / a[1]
    probe = dict(zip(names, theta.tolist()))
    probe["infiltration_ach"] += 0.1
    other = workspace.prepare(probe, periods[0]).rows.groupby("zone_id").H_heating_W_K.max().sum()
    dh_dn = (float(other) - full) / 0.1
    n_hat = theta[n_i] + (h_hat - full) / dh_dn
    return dict(status="ok", infiltration_ach=float(n_hat), heating_setpoint_C=float(theta_h),
                difference=dict(infiltration_ach=float(n_hat - theta[n_i]),
                                heating_setpoint_C=float(theta_h - theta[s_i])),
                H_full_W_K=float(h_hat), dH_dn_W_K_per_ach=float(dh_dn),
                note="regression of (E-b)/a + eta*G - o on f and -f*Te with the known terms at the estimate")
