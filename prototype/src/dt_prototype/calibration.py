"""Physical calibration of forward-model parameters against one measured meter series.

``dt-calibrate --config <json> --output <new dir>`` searches a few global input
parameters of an existing setup (``dt-prepare`` format) so that the monthly
simulated energy on a meter boundary matches the measured series on the
training months, then freezes the best parameter set as a new input snapshot and
scores it on the untouched holdout months. Source inputs are never changed.

Parameters are study overrides (``study.NUMBERS``: ``infiltration_ach``,
``wwr``, ``heating_setpoint_C``, ...), each with ``low``, ``high`` and ``start``.
A scalar set point replaces the whole set-point profile, as in studies.

Every candidate is a forward run of the prepared inputs, aligned with the
measured series by ``postprocessing.alignment`` (same carrier and meter
boundary, months of the meter clock). The objective ``cvrmse_monthly`` is the
CV(RMSE) of Guideline 14-2023 Eq. 4-4 with p = 1 over the training months, that
is the aligned months not listed in ``holdout_months``. Holdout months are read
only after the best candidate has been chosen.

Methods:

- ``signature``: at most three parameters, each paired with one feature of the
  5p_monthly energy signature (``base_load``, ``heating_slope``,
  ``heating_change_point``, ``cooling_slope``, ``cooling_change_point``). The
  signature is fitted to the measured and to the simulated training months
  (same monthly mean outdoor temperatures, from the run's weather file). Each
  step multiplies a parameter by (feature measured / feature simulated)^(1/e),
  where e = d ln(feature) / d ln(parameter) is estimated from the last two runs
  (1 at the first step, or when the estimate is not in [0.05, 20]); a step
  changes a parameter by at most a factor 2 and is clipped to [low, high], so
  parameters must be positive. It stops when every feature is within 0.5 % of
  the measured one, when no parameter moves, or at the run budget. Change
  points are searched on a 0.1 °C grid (``CHANGE_POINT_STEP_C``).
- ``sampled``: the start point and ``budget - 1`` seeded uniform draws from the
  existing sampler (``scripts/sample_study.sample_rows``), run with the existing
  study runner (``study.run_study``), ranked on the training months.
- ``bridge`` (objective ``bridge_least_squares``): the parameters are estimated
  through the tool's own monthly balance (``calibration_bridge``). The measured
  periods are listed in ``periods`` (one year each, with an EPW or monthly mean
  temperatures). Every metered series, and any sub-meter in
  ``bridge.submeters``, is attributed exactly to the zone and AHU heating and
  cooling paths. A bounded least-squares fit gives the estimate, its covariance,
  the joint 95 % region and checks; ``bridge.meter_efficiency_relative_sd`` adds
  the meter-efficiency Type B term. The setup's own weather is the reference
  year (``frozen_run``); per-period runs give the training and holdout scores.
  Outputs in ``bridge/``; see ``docs/calibration.md``.

Outputs: ``candidates.csv`` (parameters, training scores, rank, whether within
``tolerance_pct`` percentage points of the best objective, to show
non-uniqueness), ``frozen/`` (``dt-prepare`` snapshot of the best parameters),
``frozen_run/`` (a forward run of the snapshot, checked equal to the best
candidate's run), ``holdout.json`` (scores and the acceptance outcome under the
configuration's explicit ``acceptance`` limits) and ``manifest.json``.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import copy
import csv
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from dt_prototype import __version__
from dt_prototype.common.json_io import load_json
from dt_prototype.common.output_paths import validate_run_id
from dt_prototype.common.solvers import DIAGNOSTICS, ENGINE_CHOICES, RC_MODELS

SCHEMA_VERSION = "1.0"
CONFIG_KEYS = {"schema_version", "calibration_id", "description", "method", "setup", "engine", "model", "diagnostics",
               "representation", "measured", "parameters", "objective", "budget", "holdout_months", "tolerance_pct",
               "acceptance", "seed", "periods", "bridge"}
REQUIRED = {"schema_version", "calibration_id", "method", "setup", "engine", "representation", "measured",
            "parameters", "objective", "budget", "holdout_months", "tolerance_pct", "acceptance"}
METHODS = ("signature", "sampled", "bridge")
OBJECTIVES = ("cvrmse_monthly", "bridge_least_squares")
METHOD_OBJECTIVE = {"signature": "cvrmse_monthly", "sampled": "cvrmse_monthly", "bridge": "bridge_least_squares"}
BRIDGE_ONLY = ("periods", "bridge")
FEATURES = {"base_load": "beta_base_kWh_day", "heating_slope": "beta_heating_kWh_day_K",
            "heating_change_point": "heating_change_point_C", "cooling_slope": "beta_cooling_kWh_day_K",
            "cooling_change_point": "cooling_change_point_C"}
ACCEPTANCE_KEYS = {"maximum_abs_NMBE_pct", "maximum_CV_RMSE_pct", "minimum_holdout_months"}
MAX_SIGNATURE_PARAMETERS = 3
CONVERGENCE = 0.005  # signature: every feature within 0.5 % of the measured one
MINIMUM_TRAINING_MONTHS = {"signature": 6, "sampled": 2}  # 5p_monthly needs six; CV(RMSE) with p = 1 needs two
MAX_STEP_FACTOR = 2.0  # signature: one step changes a parameter by at most x2 or /2
ELASTICITY_RANGE = (0.05, 20.0)  # admissible estimates of d ln(feature) / d ln(parameter)
# signature: change-point grid of the 5p_monthly fit [°C]. Finer than the 0.5 °C default of
# the inverse model so that a change-point feature can tell set points about 0.5 °C apart
# (15 Nov 2026, WP17b; with 0.5 °C two set points 0.5 °C apart could give the same change point).
CHANGE_POINT_STEP_C = 0.1
ZONE_MODE = "sum"  # as the study runner


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _keys(value, allowed, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"{label}: unknown fields {sorted(unknown)}")


def _number(value, label, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{label} must be between {low} and {high}")
    return float(value)


def _integer(value, label, low):
    if type(value) is not int or value < low:
        raise ValueError(f"{label} must be an integer of at least {low}")
    return value


# --------------------------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------------------------- #
def load_config(path: str | Path) -> dict:
    from dt_prototype.preparation import load_setup
    from dt_prototype.study import NUMBERS
    from dt_prototype.postprocessing.alignment import MEASURED_KEYS
    path = Path(path).resolve()
    data = load_json(path)
    _keys(data, CONFIG_KEYS, "calibration")
    missing = REQUIRED - set(data)
    if missing:
        raise ValueError(f"calibration: missing fields {sorted(missing)}")
    if data["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"calibration: schema_version must be {SCHEMA_VERSION!r}")
    validate_run_id(data["calibration_id"])
    if data["method"] not in METHODS:
        raise ValueError(f"method must be one of {list(METHODS)}")
    if data["objective"] not in OBJECTIVES:
        raise ValueError(f"objective must be one of {list(OBJECTIVES)}")
    if data["objective"] != METHOD_OBJECTIVE[data["method"]]:
        raise ValueError(f"the {data['method']} method uses objective {METHOD_OBJECTIVE[data['method']]!r}")
    if data["method"] != "bridge" and set(BRIDGE_ONLY) & set(data):
        raise ValueError(f"{sorted(set(BRIDGE_ONLY) & set(data))} apply to the bridge method only")
    if data["engine"] not in ENGINE_CHOICES or data["engine"] == "all":
        raise ValueError(f"engine must be one forward engine of {[e for e in ENGINE_CHOICES if e != 'all']}")
    if "model" in data and (data["engine"] != "Dynamic_RC" or data["model"] not in RC_MODELS):
        raise ValueError("model applies only to engine Dynamic_RC (5R1C or 7R2C)")
    diagnostics = data.get("diagnostics", "core")
    if diagnostics not in DIAGNOSTICS:
        raise ValueError(f"diagnostics must be one of {list(DIAGNOSTICS)}")
    if not isinstance(data["representation"], str) or not data["representation"].strip():
        raise ValueError("representation must be non-empty text")
    setup_path = (path.parent / data["setup"]).resolve() if isinstance(data["setup"], str) else None
    if setup_path is None or not setup_path.is_file():
        raise ValueError("setup must be an existing dt-prepare setup file")
    setup = load_setup(setup_path)
    if "energy_config" not in setup:
        raise ValueError("setup must name an energy_config: calibration compares metered energy")
    measured = data["measured"]
    _keys(measured, MEASURED_KEYS, "measured")
    if set(measured) != MEASURED_KEYS or not isinstance(measured["series"], dict) or len(measured["series"]) != 1:
        raise ValueError("measured needs observations, clock and exactly one series")
    observations = (path.parent / measured["observations"]).resolve()
    if not observations.is_file():
        raise ValueError(f"measured.observations: file not found: {observations}")
    parameters = data["parameters"]
    if not isinstance(parameters, list) or not parameters:
        raise ValueError("parameters must be a non-empty list")
    names, table = set(), []
    for index, item in enumerate(parameters):
        label = f"parameters[{index}]"
        allowed = {"name", "low", "high", "start", "feature"} | ({"prior"} if data["method"] == "bridge" else set())
        _keys(item, allowed, label)
        if {"name", "low", "high", "start"} - set(item):
            raise ValueError(f"{label}: needs name, low, high and start")
        if item["name"] not in NUMBERS:
            raise ValueError(f"{label}: {item['name']!r} is not a study override; allowed {sorted(NUMBERS)}")
        if item["name"] in names:
            raise ValueError(f"{label}: duplicate parameter {item['name']}")
        names.add(item["name"])
        low, high = _number(item["low"], f"{label}.low"), _number(item["high"], f"{label}.high")
        start = _number(item["start"], f"{label}.start", low, high)
        if not low < high:
            raise ValueError(f"{label}: low must be below high")
        feature = item.get("feature")
        if data["method"] == "signature" and feature not in FEATURES:
            raise ValueError(f"{label}: the signature method needs feature in {sorted(FEATURES)}")
        if data["method"] == "signature" and low <= 0:
            raise ValueError(f"{label}: the signature method scales parameters by ratios; low must be above 0")
        if data["method"] == "sampled" and feature is not None:
            raise ValueError(f"{label}: feature applies to the signature method only")
        table.append(dict(name=item["name"], low=low, high=high, start=start, feature=feature,
                          **({"prior": item["prior"]} if "prior" in item else {})))
    if data["method"] == "bridge":
        pass  # checked below, after the holdout months
    elif data["method"] == "signature":
        if len(table) > MAX_SIGNATURE_PARAMETERS:
            raise ValueError(f"the signature method adjusts at most {MAX_SIGNATURE_PARAMETERS} parameters")
        features = [item["feature"] for item in table]
        if len(set(features)) != len(features):
            raise ValueError("each signature feature can steer one parameter only")
        if "seed" in data:
            raise ValueError("seed applies to the sampled method only")
    else:
        if "seed" not in data:
            raise ValueError("the sampled method needs an explicit seed")
        _integer(data["seed"], "seed", 0)
    budget = _integer(data["budget"], "budget", 2)
    holdout = data["holdout_months"]
    if (not isinstance(holdout, list) or not holdout or len(set(holdout)) != len(holdout)
            or any(not isinstance(m, str) or len(m) != 7 or m[4] != "-" for m in holdout)):
        raise ValueError("holdout_months must be a non-empty list of distinct YYYY-MM months")
    for month in holdout:
        pd.Period(month, freq="M")
    bridge = None
    if data["method"] == "bridge":
        from dt_prototype.calibration_bridge.run import validate as validate_bridge
        bridge = validate_bridge(data, path, table, sorted(holdout), measured["series"], data["engine"])
        if budget < bridge["minimum_runs"]:
            raise ValueError(f"budget {budget} is below the {bridge['minimum_runs']} forward runs the bridge method "
                             f"needs for {len(bridge['periods'])} period(s)")
    else:
        minimum = MINIMUM_TRAINING_MONTHS[data["method"]]
        if 12 - len(holdout) < minimum:
            raise ValueError(f"{len(holdout)} holdout months leave fewer than {minimum} training months of the year "
                             f"for the {data['method']} method")
    acceptance = data["acceptance"]
    _keys(acceptance, ACCEPTANCE_KEYS, "acceptance")
    if set(acceptance) != ACCEPTANCE_KEYS:
        raise ValueError(f"acceptance needs {sorted(ACCEPTANCE_KEYS)} (no defaults)")
    acceptance = dict(maximum_abs_NMBE_pct=_number(acceptance["maximum_abs_NMBE_pct"], "maximum_abs_NMBE_pct", 0),
                      maximum_CV_RMSE_pct=_number(acceptance["maximum_CV_RMSE_pct"], "maximum_CV_RMSE_pct", 0),
                      minimum_holdout_months=_integer(acceptance["minimum_holdout_months"],
                                                      "minimum_holdout_months", 1))
    return dict(path=path, data=data, calibration_id=data["calibration_id"], description=data.get("description", ""),
                method=data["method"], setup_path=setup_path, setup=setup, engine=data["engine"],
                model=data.get("model"), diagnostics=diagnostics, representation=data["representation"],
                observations=observations, clock=measured["clock"], series=measured["series"], parameters=table,
                objective=data["objective"], budget=budget, holdout=sorted(holdout),
                tolerance_pct=_number(data["tolerance_pct"], "tolerance_pct", 0), acceptance=acceptance,
                seed=data.get("seed"), bridge=bridge,
                extra_inputs=[] if bridge is None else [Path(p) for p in bridge["extra_inputs"]])


# --------------------------------------------------------------------------------------------- #
# Evaluating a forward run
# --------------------------------------------------------------------------------------------- #
def _aligned(config: dict, run: Path) -> pd.DataFrame:
    from dt_prototype.Inverse_models.data import validate_clock
    from dt_prototype.postprocessing import alignment
    sid, meta = next(iter(config["series"].items()))
    checked = dict(meta, simulated_column=alignment.simulated_column(meta, f"measured.series[{sid!r}]"))
    table, _ = alignment.align(dict(alignment_id=config["calibration_id"], results=run, model=_model(config),
                                    representation=config["representation"], observations=config["observations"],
                                    clock=validate_clock(config["clock"]), series={sid: checked}))
    return table


def _model(config: dict) -> str:
    return f"Dynamic_RC {config['model']}" if config["engine"] == "Dynamic_RC" and config["model"] else config["engine"]


def split_months(table: pd.DataFrame, holdout: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    aligned = table[table.aligned]
    return aligned[~aligned.period.isin(holdout)], aligned[aligned.period.isin(holdout)]


def scores(part: pd.DataFrame) -> dict:
    from dt_prototype.postprocessing.alignment import calibration_metrics
    metrics = calibration_metrics(part.measured_kWh, part.simulated_kWh)
    return dict(months=int(len(part)), cv_rmse_pct=metrics["cv_rmse"], nmbe_pct=metrics["nmbe"])


def monthly_temperature(project_json: Path) -> dict:
    from dt_prototype.common.preprocessing.weather import read_epw
    project = load_json(project_json)
    df, _ = read_epw(project["inputs"]["weather_epw"], project["inputs"]["calendar_year"])
    return {f"{period}": float(value) for period, value in
            df.temp_air.groupby(df.index.strftime("%Y-%m")).mean().items()}


def signature(part: pd.DataFrame, column: str, temperature: dict):
    from dt_prototype.Monthly_SS_simplified.five_parameter import FiveParameterConfig, fit_five_parameter
    days = np.array([pd.Period(p, freq="M").days_in_month for p in part.period], dtype=float)
    temps = np.array([temperature[p] for p in part.period], dtype=float)
    return fit_five_parameter(temps, part[column].to_numpy(dtype=float) / days,
                              FiveParameterConfig(change_point_step_C=CHANGE_POINT_STEP_C))


def _forward(config: dict, overrides: dict, folder: Path) -> Path:
    """One candidate: a dt-prepare snapshot with the overrides, then the forward energy run."""
    from dt_prototype.Energy_carriers.workflow import run_project
    from dt_prototype.Monthly_SS_VBDD import VBOptions
    from dt_prototype.preparation import prepare_setup
    inputs = prepare_setup(copy.deepcopy(config["setup"]), folder / "inputs", overrides)
    log = io.StringIO()
    with redirect_stdout(log), redirect_stderr(log):
        run_project(inputs / "project.json", inputs / "energy.json", folder / "energy", engine=config["engine"],
                    model=config["model"], zone_mode=ZONE_MODE, vb_solar="direct", vb_options=VBOptions(),
                    diagnostics=config["diagnostics"], progress=lambda *a, **k: None)
    manifest = load_json(folder / "energy" / "manifest.json")
    if manifest.get("status") != "complete":
        raise RuntimeError(f"forward run {folder.name} ended with status {manifest.get('status')!r}")
    return folder / "energy"


def _candidate(config, candidate_id, values, run, extra=None) -> dict:
    train, _ = split_months(_aligned(config, run), config["holdout"])
    score = scores(train)
    return dict(candidate_id=candidate_id, **{item["name"]: values[item["name"]] for item in config["parameters"]},
                train_months=score["months"], train_cv_rmse_pct=score["cv_rmse_pct"], train_nmbe_pct=score["nmbe_pct"],
                run=str(run), **(extra or {}))


# --------------------------------------------------------------------------------------------- #
# Methods
# --------------------------------------------------------------------------------------------- #
def run_signature(config: dict, out: Path) -> tuple[list[dict], dict]:
    parameters = config["parameters"]
    values = {item["name"]: item["start"] for item in parameters}
    elasticity = {item["name"]: 1.0 for item in parameters}
    history, candidates, measured_features, temperature = [], [], None, None
    stop = "budget"
    for step in range(config["budget"]):
        candidate_id = f"c{step + 1:03d}"
        run = _forward(config, values, out / "candidates" / candidate_id)
        if temperature is None:
            temperature = monthly_temperature(out / "candidates" / candidate_id / "inputs" / "project.json")
        train, _ = split_months(_aligned(config, run), config["holdout"])
        if measured_features is None:
            fit = signature(train, "measured_kWh", temperature)
            measured_features = {key: getattr(fit, attr) for key, attr in FEATURES.items()}
            measured_fit = fit
        fit = signature(train, "simulated_kWh", temperature)
        simulated = {key: getattr(fit, attr) for key, attr in FEATURES.items()}
        extra = {f"simulated_{item['feature']}": simulated[item["feature"]] for item in parameters}
        extra.update(fit_status=fit.fit_status, fit_warnings="|".join(fit.warning_codes))
        candidates.append(_candidate(config, candidate_id, values, run, extra))
        history.append((dict(values), simulated))
        ratios = {item["feature"]: _ratio(measured_features[item["feature"]], simulated[item["feature"]])
                  for item in parameters}
        if all(ratio is not None and abs(ratio - 1.0) <= CONVERGENCE for ratio in ratios.values()):
            stop = "converged"
            break
        if step + 1 == config["budget"]:
            break
        proposal = {}
        for item in parameters:
            name, feature = item["name"], item["feature"]
            ratio = ratios[feature]
            if len(history) > 1:
                elasticity[name] = _elasticity(history[-2][0][name], values[name], history[-2][1][feature],
                                               simulated[feature], elasticity[name])
            factor = 1.0 if ratio is None or ratio <= 0 else ratio ** (1.0 / elasticity[name])
            factor = min(max(factor, 1.0 / MAX_STEP_FACTOR), MAX_STEP_FACTOR)
            proposal[name] = float(min(max(values[name] * factor, item["low"]), item["high"]))
        if all(abs(proposal[k] - values[k]) <= 1e-9 * max(1.0, abs(values[k])) for k in values):
            stop = "no_parameter_moves"
            break
        values = proposal
    details = dict(stop_reason=stop, measured_signature={key: measured_features[key] for key in FEATURES},
                   measured_fit_status=measured_fit.fit_status, measured_fit_warnings=list(measured_fit.warning_codes),
                   pairs={item["name"]: item["feature"] for item in parameters}, convergence=CONVERGENCE)
    return candidates, details


def _elasticity(p0: float, p1: float, f0: float, f1: float, previous: float) -> float:
    """d ln F / d ln p from the last two runs; the previous value when it cannot be estimated."""
    if min(p0, p1, f0, f1) <= 0 or p0 == p1 or f0 == f1:
        return previous
    value = (math.log(f1) - math.log(f0)) / (math.log(p1) - math.log(p0))
    return value if ELASTICITY_RANGE[0] <= value <= ELASTICITY_RANGE[1] else previous


def _ratio(measured: float, simulated: float):
    if simulated == 0 or measured == 0:
        return 1.0 if simulated == measured else None
    return measured / simulated


def _sampler():
    path = Path(__file__).resolve().parents[2] / "scripts" / "sample_study.py"
    spec = importlib.util.spec_from_file_location("dt_sample_study", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_sampled(config: dict, out: Path) -> tuple[list[dict], dict]:
    from dt_prototype.preparation import write_json
    from dt_prototype.study import run_study
    plan = out / "study_plan"
    plan.mkdir(parents=True)
    profile = dict(setup=str(config["setup_path"]), workflow="energy", engine=config["engine"],
                   diagnostics=config["diagnostics"], zone_mode=ZONE_MODE)
    if config["model"]:
        profile["model"] = config["model"]
    settings = dict(schema_version="1.0", description=f"calibration {config['calibration_id']}",
                    study_template="study.json", sample_count=config["budget"] - 1, seed=config["seed"],
                    parameters={item["name"]: dict(distribution="uniform", low=item["low"], high=item["high"])
                                for item in config["parameters"]},
                    scenarios=[dict(scenario_id="calibration", profile_id="calibration", overrides={})])
    samples, rows, audit = _sampler().sample_rows(settings) if config["budget"] > 1 else ([], [], {})
    start = dict(run_id="start", profile_id="calibration", scenario_id="calibration", sample_id="start",
                 seed=config["seed"], **{item["name"]: item["start"] for item in config["parameters"]})
    rows = [start] + rows
    names = [item["name"] for item in config["parameters"]]
    with (plan / "runs.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["run_id", "profile_id", "scenario_id", "sample_id", "seed", *names])
        writer.writeheader()
        for row in rows:
            writer.writerow({key: (repr(float(value)) if key in names else value) for key, value in row.items()})
    write_json(plan / "study.json", dict(schema_version="1.0", description=settings["description"],
                                         runs_csv="runs.csv", profiles={"calibration": profile}, stop_on_error=True))
    write_json(plan / "sampling.json", settings)
    log = io.StringIO()
    with redirect_stdout(log), redirect_stderr(log):
        study = run_study(plan / "study.json", out / "study")
    manifest = load_json(Path(study) / "manifest.json")
    if manifest["status"] != "complete":
        failed = {k: v.get("diagnostic") for k, v in manifest["jobs"].items() if v["state"] != "complete"}
        raise RuntimeError(f"study runs failed: {failed}")
    candidates = []
    for row in rows:
        job = manifest["jobs"][row["run_id"]]
        values = {name: float(job["row"][name]) for name in names}
        candidates.append(_candidate(config, row["run_id"], values, Path(job["results"]),
                                     dict(sample_id=row["sample_id"])))
    return candidates, dict(sampler=audit, study=str(study), samples=len(samples))


# --------------------------------------------------------------------------------------------- #
# Ranking, freezing, holdout
# --------------------------------------------------------------------------------------------- #
def rank(candidates: list[dict], tolerance: float) -> pd.DataFrame:
    table = pd.DataFrame(candidates)
    objective = table.train_cv_rmse_pct.astype(float)
    if objective.isna().all():
        raise ValueError("no candidate has a training CV(RMSE): too few aligned training months")
    order = objective.fillna(math.inf).rank(method="first").astype(int)
    table.insert(1, "rank", order)
    best = float(objective.min())
    table["within_tolerance"] = objective <= best + tolerance
    return table


def _forward_frozen(config: dict, frozen: Path, folder: Path) -> Path:
    from dt_prototype.Energy_carriers.workflow import run_project
    from dt_prototype.Monthly_SS_VBDD import VBOptions
    log = io.StringIO()
    with redirect_stdout(log), redirect_stderr(log):
        run_project(frozen / "project.json", frozen / "energy.json", folder, engine=config["engine"],
                    model=config["model"], zone_mode=ZONE_MODE, vb_solar="direct", vb_options=VBOptions(),
                    diagnostics=config["diagnostics"], progress=lambda *a, **k: None)
    return folder


def _same_results(a: Path, b: Path) -> bool:
    return all(_sha256(a / name) == _sha256(b / name) for name in ("energy_monthly.csv", "energy_annual.csv"))


def holdout_scores(config: dict, run: Path) -> dict:
    """Training and holdout scores of one run and the acceptance outcome (holdout read here only)."""
    train, holdout = split_months(_aligned(config, run), config["holdout"])
    return score_tables(config, train, holdout)


def score_tables(config: dict, train: pd.DataFrame, holdout: pd.DataFrame) -> dict:
    """Training and holdout scores of aligned months and the acceptance outcome."""
    training, testing = scores(train), scores(holdout)
    limits, reasons = config["acceptance"], []
    if testing["months"] < limits["minimum_holdout_months"]:
        reasons.append(f"{testing['months']} aligned holdout months, fewer than {limits['minimum_holdout_months']}")
    if not math.isfinite(testing["nmbe_pct"]) or abs(testing["nmbe_pct"]) > limits["maximum_abs_NMBE_pct"]:
        reasons.append(f"holdout NMBE {testing['nmbe_pct']:.3f} % outside +/-{limits['maximum_abs_NMBE_pct']} %")
    if not math.isfinite(testing["cv_rmse_pct"]) or testing["cv_rmse_pct"] > limits["maximum_CV_RMSE_pct"]:
        reasons.append(f"holdout CV(RMSE) {testing['cv_rmse_pct']:.3f} % above {limits['maximum_CV_RMSE_pct']} %")
    return dict(training=training, holdout=testing, holdout_months=config["holdout"],
                holdout_months_aligned=sorted(holdout.period), acceptance=limits,
                outcome="accepted" if not reasons else "rejected", reasons=reasons,
                note="holdout months are read only after the best candidate is chosen; metrics use p = 1")


def calibrate(config_path: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    from dt_prototype.preparation import prepare_setup
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    config = load_config(config_path)
    inputs = {str(config["path"]): _sha256(config["path"]), str(config["setup_path"]): _sha256(config["setup_path"]),
              str(config["observations"]): _sha256(config["observations"])}
    inputs.update({str(p): _sha256(p) for p in config.get("extra_inputs", [])})
    output.mkdir(parents=True)
    manifest = dict(schema_version=SCHEMA_VERSION, status="running", tool="dt-calibrate", version=__version__,
                    started_utc=datetime.now(timezone.utc).isoformat(), command=command,
                    calibration_id=config["calibration_id"], method=config["method"], input_hashes=inputs)
    _write(output / "manifest.json", manifest)
    try:
        return _calibrate(config, output, manifest, inputs)
    except (Exception, KeyboardInterrupt) as error:
        manifest.update(status="failed", error=f"{type(error).__name__}: {error}",
                        completed_utc=datetime.now(timezone.utc).isoformat())
        _write(output / "manifest.json", manifest)
        raise


def _calibrate(config: dict, output: Path, manifest: dict, inputs: dict) -> Path:
    from dt_prototype.preparation import prepare_setup
    if config["method"] == "bridge":
        from dt_prototype.calibration_bridge.run import run_bridge as method
    else:
        method = run_signature if config["method"] == "signature" else run_sampled
    candidates, details = method(config, output)
    bridge_holdout = details.pop("_holdout", None)
    if len(candidates) > config["budget"] or details.get("forward_runs", 0) > config["budget"]:
        raise RuntimeError("run budget exceeded")
    table = rank(candidates, config["tolerance_pct"])
    table.to_csv(output / "candidates.csv", index=False)
    best = table.sort_values("rank").iloc[0]
    values = {item["name"]: float(best[item["name"]]) for item in config["parameters"]}
    frozen = prepare_setup(copy.deepcopy(config["setup"]), output / "frozen", values)
    frozen_run = _forward_frozen(config, frozen, output / "frozen_run")
    reproduced = _same_results(Path(best["run"]), frozen_run)
    if not reproduced:
        raise RuntimeError("the frozen snapshot does not reproduce the best candidate's run")
    # bridge: the holdout months lie in the measured periods, scored from their own runs at the estimate
    holdout = bridge_holdout if bridge_holdout is not None else holdout_scores(config, frozen_run)
    _write(output / "holdout.json", holdout)
    hashed = ["candidates.csv", "holdout.json"]
    if config["method"] == "bridge":   # B7: one calibration card per run
        from dt_prototype.calibration_bridge.card import write_card
        hashed += write_card(config, output, holdout, reproduced)
    if any(_sha256(Path(path)) != digest for path, digest in inputs.items()):
        raise ValueError("calibration inputs changed during the runs")
    manifest.update(
        status="complete", completed_utc=datetime.now(timezone.utc).isoformat(), engine=config["engine"],
        model=config["model"], diagnostics=config["diagnostics"], representation=config["representation"],
        objective=dict(name=config["objective"], definition=(
            "CV(RMSE), Guideline 14-2023 Eq. 4-4, p = 1, training months only" if config["method"] != "bridge" else
            "bounded least squares of the metered series against the monthly balance paths (bridge/estimate.json); "
            "training scores: CV(RMSE) and NMBE of the per-period forward runs, p = 1")),
        parameters=config["parameters"], budget=config["budget"],
        forward_runs=details.get("forward_runs", len(candidates)) if config["method"] == "bridge" else len(candidates),
        seed=config["seed"], holdout_months=config["holdout"], tolerance_pct=config["tolerance_pct"],
        best=dict(candidate_id=str(best["candidate_id"]), values=values,
                  train_cv_rmse_pct=float(best["train_cv_rmse_pct"]), train_nmbe_pct=float(best["train_nmbe_pct"])),
        within_tolerance=table[table.within_tolerance].candidate_id.tolist(),
        frozen_inputs=str(frozen), frozen_run=str(frozen_run), frozen_run_reproduces_best=reproduced,
        holdout_outcome=holdout["outcome"], method_details=details,
        output_hashes={name: _sha256(output / name) for name in hashed})
    _write(output / "manifest.json", manifest)
    return output


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calibrate global forward-model parameters against a measured meter")
    parser.add_argument("--config", type=Path, required=True, help="Calibration configuration JSON (schema 1.0)")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-calibrate", *argv]
    out = calibrate(args.config, args.output, command)
    manifest = load_json(out / "manifest.json")
    best = manifest["best"]
    print(f"Calibration complete: {out}")
    print(f"  best {best['candidate_id']}: {best['values']}, training CV(RMSE) {best['train_cv_rmse_pct']:.3f} %")
    print(f"  {len(manifest['within_tolerance'])} candidate(s) within {manifest['tolerance_pct']} points of the best; "
          f"holdout {manifest['holdout_outcome']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
