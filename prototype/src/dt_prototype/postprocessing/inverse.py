"""KPIs from fitted inverse models (E4, E5, E6, OR5, R5) and from M&V comparisons (E2, E3, C4, EC4).

Streams, read from ``dt-inverse-models`` output folders named in
``sources.inverse_runs`` (``run_id``, ``results``, ``role``, ``baseline``):

- ``inverse.predictions``: ``predictions.csv`` (observed, predicted, residual
  per interval, with the series identity);
- ``inverse.metrics``: ``metrics.csv`` (CV(RMSE), NMBE per split and resolution);
- ``inverse.parameters``: the saved ``artifact.json`` files, whose hashes are
  checked against ``model_index.json``.

Roles: ``fit`` (the baseline model, operation fit), ``reporting`` (the saved
models of a fit run predicting or evaluating the reporting period with its
observed energy) and ``normalisation`` (the saved models predicting a
normal-year weather). A reporting or normalisation run must have used the fit
run's models (equal model-index hash), the same clock and the same series
identities (building, carrier, meter boundary); otherwise the run stops.

Every row takes ``basis`` from the ``source_type`` of its series in the run it
comes from (fit rows from the fit run, M&V rows from the reporting or
normalisation run); the catalogue's ``basis`` is only the default.

Savings follow docs/extensions_and_kpis.md: predicted baseline (counterfactual)
minus observed, on the common eligible support (valid intervals with both an
observed and a predicted value, split not ``excluded``). Residuals in the
inverse exports are observed minus predicted; the sign is not reused for savings.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from dt_prototype.common.json_io import load_json
from . import mv_statistics as stats
from .streams import sha256
from .tables import MissingInput, record

ROLES = ("fit", "reporting", "normalisation")
RUN_KEYS = {"run_id", "results", "role", "baseline"}
MV_KEYS = {"confidence", "t_convention", "autocorrelation", "emission_factor_kgCO2e_per_kWh",
           "energy_price_per_kWh", "currency", "metered_to_heat_factor"}
IDENTITY_KEYS = ("building_id", "carrier", "meter_boundary_id")
SOURCE_TYPES = ("measured", "simulated")  # the series metadata of the inverse layer
TEXT = {"series_id": str, "model_id": str, "building_id": str, "scenario_id": str, "split": str, "quality": str,
        "carrier": str, "meter_boundary_id": str, "backend": str}
SUB_MONTHLY_HOURS = 28 * 24


@dataclass(frozen=True)
class InverseSelection:
    run_id: str
    results: Path
    role: str
    baseline: str | None


@dataclass(frozen=True)
class MVSettings:
    confidence: float = 0.95
    t_convention: str = "two_sided"
    autocorrelation: str = "sub_monthly"
    emission_factor: float | None = None
    energy_price: float | None = None
    currency: str | None = None
    metered_to_heat_factor: float | None = None


def parse_inverse_runs(value, base: Path) -> tuple[InverseSelection, ...]:
    from dt_prototype.common.output_paths import validate_run_id
    if not isinstance(value, list):
        raise ValueError("sources.inverse_runs must be a list")
    runs = []
    for index, item in enumerate(value):
        label = f"sources.inverse_runs[{index}]"
        if not isinstance(item, dict) or set(item) - RUN_KEYS or not {"run_id", "results", "role"} <= set(item):
            raise ValueError(f"{label}: needs run_id, results, role and, for reporting or normalisation, baseline")
        validate_run_id(item["run_id"])
        if item["role"] not in ROLES:
            raise ValueError(f"{label}: role must be one of {list(ROLES)}")
        baseline = item.get("baseline")
        if (item["role"] == "fit") != (baseline is None):
            raise ValueError(f"{label}: a fit run has no baseline; reporting and normalisation runs name their fit run")
        if not isinstance(item["results"], str) or not item["results"].strip():
            raise ValueError(f"{label}: results must be a folder path")
        runs.append(InverseSelection(item["run_id"], (base / item["results"]).resolve(), item["role"], baseline))
    ids = [run.run_id for run in runs]
    if len(set(ids)) != len(ids):
        raise ValueError("sources.inverse_runs: duplicate run_id")
    fits = {run.run_id for run in runs if run.role == "fit"}
    for run in runs:
        if run.baseline is not None and run.baseline not in fits:
            raise ValueError(f"inverse run {run.run_id}: baseline {run.baseline!r} is not a fit run")
    return tuple(runs)


def parse_mv(value) -> MVSettings:
    if value is None:
        return MVSettings()
    if not isinstance(value, dict) or set(value) - MV_KEYS:
        raise ValueError(f"settings.mv: unknown fields {sorted(set(value or {}) - MV_KEYS)}")
    confidence = value.get("confidence", 0.95)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.5 <= confidence < 1:
        raise ValueError("settings.mv.confidence must be a number in [0.5, 1)")
    if value.get("t_convention", "two_sided") not in stats.T_CONVENTIONS:
        raise ValueError(f"settings.mv.t_convention must be one of {list(stats.T_CONVENTIONS)}")
    if value.get("autocorrelation", "sub_monthly") not in stats.AUTOCORRELATION:
        raise ValueError(f"settings.mv.autocorrelation must be one of {list(stats.AUTOCORRELATION)}")
    numbers = {}
    for key in ("emission_factor_kgCO2e_per_kWh", "energy_price_per_kWh", "metered_to_heat_factor"):
        number = value.get(key)
        if number is not None and (isinstance(number, bool) or not isinstance(number, (int, float))
                                   or not math.isfinite(number) or number < 0):
            raise ValueError(f"settings.mv.{key} must be a non-negative number or null")
        numbers[key] = None if number is None else float(number)
    currency = value.get("currency")
    if numbers["energy_price_per_kWh"] is not None and (not isinstance(currency, str) or len(currency) != 3):
        raise ValueError("settings.mv.currency (three letters) is needed with energy_price_per_kWh")
    return MVSettings(float(confidence), value.get("t_convention", "two_sided"),
                      value.get("autocorrelation", "sub_monthly"), numbers["emission_factor_kgCO2e_per_kWh"],
                      numbers["energy_price_per_kWh"], currency, numbers["metered_to_heat_factor"])


@dataclass
class InverseRun:
    selection: InverseSelection
    manifest: dict
    predictions: pd.DataFrame
    metrics: pd.DataFrame
    artifacts: dict  # (series_id, model_id) -> artifact
    hashes: dict = field(default_factory=dict)

    @property
    def run_id(self) -> str:
        return self.selection.run_id


def read_inverse_run(selection: InverseSelection) -> InverseRun:
    folder = selection.results
    if not (folder / "manifest.json").is_file():
        raise FileNotFoundError(f"inverse run {selection.run_id}: missing {folder / 'manifest.json'}")
    manifest = load_json(folder / "manifest.json")
    if manifest.get("status") != "complete":
        raise ValueError(f"inverse run {selection.run_id}: the run must be complete, not {manifest.get('status')!r}")
    names = ("manifest.json", "predictions.csv", "metrics.csv", "model_index.json")
    for name in names:
        if not (folder / name).is_file():
            raise FileNotFoundError(f"inverse run {selection.run_id}: missing {folder / name}")
    hashes = {str(folder / name): sha256(folder / name) for name in names}
    expected = {"fit": {"fit"}, "reporting": {"predict", "evaluate"}, "normalisation": {"predict", "evaluate"}}
    if manifest.get("operation") not in expected[selection.role]:
        raise ValueError(f"inverse run {selection.run_id}: role {selection.role} needs operation "
                         f"{sorted(expected[selection.role])}")
    predictions = pd.read_csv(folder / "predictions.csv", dtype=TEXT, keep_default_na=False,
                              float_precision="round_trip")
    for column in ("observed_energy_kWh", "predicted_energy_kWh", "residual_energy_kWh", "duration_h"):
        predictions[column] = pd.to_numeric(predictions[column].replace("", np.nan))
    predictions["interval_start"] = pd.to_datetime(predictions.interval_start, utc=True)
    metrics = pd.read_csv(folder / "metrics.csv", dtype=TEXT, keep_default_na=False)
    artifacts = {}
    if selection.role == "fit":
        index = load_json(folder / "model_index.json")
        for entry in index.get("models", []):
            path = (folder / entry["artifact"]).resolve()
            if not path.is_relative_to(folder) or sha256(path) != entry["sha256"]:
                raise ValueError(f"inverse run {selection.run_id}: artifact path or hash mismatch")
            artifact = load_json(path)
            artifacts[(artifact["series_id"], artifact["model_id"])] = artifact
            hashes[str(path)] = entry["sha256"]
    return InverseRun(selection, manifest, predictions, metrics, artifacts, hashes)


def check_links(runs: dict) -> None:
    """Reporting and normalisation runs must use their fit run's saved models, clock and identities."""
    for run in runs.values():
        if run.selection.baseline is None:
            continue
        fit = runs[run.selection.baseline]
        label = f"inverse run {run.run_id}"
        if run.manifest.get("model_index_sha256") != sha256(fit.selection.results / "model_index.json"):
            raise ValueError(f"{label}: it did not use the saved models of fit run {fit.run_id}")
        if run.manifest.get("clock") != fit.manifest.get("clock"):
            raise ValueError(f"{label}: clock differs from fit run {fit.run_id}")
        for series_id, identity in run.manifest.get("series", {}).items():
            reference = fit.manifest.get("series", {}).get(series_id)
            if reference is None or any(identity.get(k) != reference.get(k) for k in IDENTITY_KEYS):
                raise ValueError(f"{label}: series {series_id} has another building, carrier or meter boundary")


def _identity(run: InverseRun, series_id: str, model_id: str, **extra) -> dict:
    """Identity fields of a row; ``basis`` is the series' source type in this run, not the catalogue default."""
    series = run.manifest["series"][series_id]
    if series.get("source_type") not in SOURCE_TYPES:
        raise ValueError(f"inverse run {run.run_id}: series {series_id} needs source_type {list(SOURCE_TYPES)}")
    return dict(building_id=str(series.get("building_id", "")), scenario_id=str(series.get("scenario_id", "")),
                basis=series["source_type"], model=model_id,
                boundary_id=f"{series.get('carrier', '')}|{series.get('meter_boundary_id', '')}",
                source_run_id=run.run_id, **extra)


def _native(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.sort_values("interval_start", kind="stable")


def _resolution(frame: pd.DataFrame) -> str:
    hours = float(frame.duration_h.median())
    return "hourly" if hours <= 1 else "daily" if hours <= 24 else "monthly"


def _eligible(frame: pd.DataFrame) -> pd.DataFrame:
    keep = (frame.quality.eq("valid") & frame.observed_energy_kWh.notna() & frame.predicted_energy_kWh.notna()
            & ~frame.split.eq("excluded"))
    return frame[keep]


def _groups(run: InverseRun):
    for (series_id, model_id), frame in run.predictions.groupby(["series_id", "model_id"], sort=True):
        yield series_id, model_id, _native(frame)


def _parameter_count(fit: InverseRun, series_id: str, model_id: str) -> int | None:
    artifact = fit.artifacts.get((series_id, model_id))
    if artifact is None or artifact.get("backend") != "5p_monthly":
        return None
    parameters = artifact["payload"].get("parameters", {})
    if "beta_heating_kWh_day_K" not in parameters:
        return None
    # Linearised model of Annex B: change points known; one intercept plus each active slope.
    return 1 + int(parameters["beta_heating_kWh_day_K"] != 0) + int(parameters.get("beta_cooling_kWh_day_K", 0) != 0)


def metric_rows(row, ctx) -> list[dict]:
    metric = row.params["metric"]
    fits = [run for run in ctx.inverse_runs.values() if run.selection.role == "fit"]
    if not fits:
        raise MissingInput("no fit run in sources.inverse_runs")
    records = []
    if metric in ("cv_rmse", "nmbe"):
        column = "CV_RMSE_pct" if metric == "cv_rmse" else "NMBE_pct"
        for run in fits:
            for item in run.metrics.itertuples():
                value = pd.to_numeric(getattr(item, column), errors="coerce")
                records.append(record(row, "building", row.unit, float(value), "complete" if np.isfinite(value)
                                      else "undefined", period=item.split, resolution=item.resolution,
                                      **_identity(run, item.series_id, item.model_id)))
        return records
    if metric == "normalised_residual":
        for fit in fits:
            linked = [fit] + [run for run in ctx.inverse_runs.values() if run.selection.baseline == fit.run_id
                              and run.selection.role == "reporting"]
            for series_id, model_id, frame in _groups(fit):
                train = _eligible(frame[frame.split.eq("train")])
                sigma = float(train.residual_energy_kWh.std(ddof=1)) if len(train) > 1 else math.nan
                for run in linked:
                    part = run.predictions[(run.predictions.series_id == series_id)
                                           & (run.predictions.model_id == model_id)]
                    part = _eligible(_native(part))
                    part = part[~part.split.eq("train")]
                    extra = {} if run is fit else {"baseline_run_id": fit.run_id}
                    for item in part.itertuples():
                        value = item.residual_energy_kWh / sigma if sigma > 0 else math.nan
                        records.append(record(row, "building", row.unit, value, "complete" if sigma > 0 else
                                              "undefined_zero_training_spread",
                                              period=item.interval_start.isoformat(), resolution=_resolution(part),
                                              **_identity(run, series_id, model_id, **extra)))
        return records
    if metric in ("fsu_fraction", "fsu_absolute"):
        mv = ctx.mv
        reports = [run for run in ctx.inverse_runs.values() if run.selection.role == "reporting"]
        if not reports:
            raise MissingInput("no reporting run in sources.inverse_runs")
        for report in reports:
            fit = ctx.inverse_runs[report.selection.baseline]
            for series_id, model_id, frame in _groups(report):
                fit_frame = fit.predictions[(fit.predictions.series_id == series_id)
                                            & (fit.predictions.model_id == model_id)]
                train = _eligible(_native(fit_frame)[fit_frame.split.eq("train")])
                reporting = _eligible(frame)
                identity = _identity(report, series_id, model_id, baseline_run_id=fit.run_id,
                                     resolution=_resolution(frame))
                p = _parameter_count(fit, series_id, model_id)
                if p is None:
                    records.append(record(row, "building", row.unit, math.nan, "parameter_count_unknown", **identity))
                    continue
                sub_monthly = float(train.duration_h.median()) < SUB_MONTHLY_HOURS
                correct = mv.autocorrelation != "never" and sub_monthly
                result = stats.savings_uncertainty(
                    residuals=train.residual_energy_kWh, observed_baseline=train.observed_energy_kWh,
                    n_parameters=p, reporting_predicted=reporting.predicted_energy_kWh,
                    reporting_observed=reporting.observed_energy_kWh, confidence=mv.confidence,
                    t_convention=mv.t_convention, correct_autocorrelation=correct)
                if correct and mv.autocorrelation == "sub_monthly_rho_0_5" and result["rho"] < 0.5:
                    result = stats.savings_uncertainty(
                        residuals=train.residual_energy_kWh, observed_baseline=train.observed_energy_kWh,
                        n_parameters=p, reporting_predicted=reporting.predicted_energy_kWh,
                        reporting_observed=reporting.observed_energy_kWh, confidence=mv.confidence,
                        t_convention=mv.t_convention, correct_autocorrelation=False)
                if metric == "fsu_absolute":
                    value, status = result["absolute_uncertainty"], "complete"
                else:
                    value = 100.0 * result["fractional_uncertainty"]
                    status = "complete" if np.isfinite(value) else "no_savings"
                records.append(record(row, "building", row.unit, value, status, **identity))
                ctx.extra_details.setdefault("r5", []).append(dict(series_id=series_id, model_id=model_id,
                                                                    reporting_run=report.run_id, **result))
        return records
    raise ValueError(f"{row.kpi_id}:{row.variant}: unknown metric {metric}")


def parameter_rows(row, ctx) -> list[dict]:
    parameter = row.params["parameter"]
    fits = [run for run in ctx.inverse_runs.values() if run.selection.role == "fit"]
    if not fits:
        raise MissingInput("no fit run in sources.inverse_runs")
    factor = None
    if row.params.get("basis") == "heat":
        factor = ctx.mv.metered_to_heat_factor
        if factor is None:
            raise MissingInput("settings.mv.metered_to_heat_factor is not set")
    records = []
    for run in fits:
        for (series_id, model_id), artifact in sorted(run.artifacts.items()):
            if artifact.get("backend") != "5p_monthly":
                continue
            values = artifact["payload"].get("parameters", {})
            slope = values.get("beta_heating_kWh_day_K")
            identity = _identity(run, series_id, model_id, resolution="monthly")
            if slope is None:
                continue
            if slope == 0:
                records.append(record(row, "building", row.unit, math.nan, "no_heating_regime", **identity))
                continue
            if parameter == "heating_change_point_C":
                value, status = float(values["heating_change_point_C"]), "complete"
            else:
                value = float(slope) * 1000.0 / 24.0  # kWh/day/K -> W/K of metered energy
                status = "metered_energy_basis"
                if factor is not None:
                    value, status = value * factor, "heat_basis"
            records.append(record(row, "building", row.unit, value, status, **identity))
    if not records:
        raise MissingInput("no 5p_monthly model in the fit runs")
    return records


def mv_rows(row, ctx) -> list[dict]:
    quantity = row.params["quantity"]
    role = "normalisation" if quantity == "normalised_baseline" else "reporting"
    runs = [run for run in ctx.inverse_runs.values() if run.selection.role == role]
    if not runs:
        raise MissingInput(f"no {role} run in sources.inverse_runs")
    mv = ctx.mv
    factor, unit = 1.0, row.unit
    if quantity == "carbon_savings":
        if mv.emission_factor is None:
            raise MissingInput("settings.mv.emission_factor_kgCO2e_per_kWh is not set")
        factor = mv.emission_factor
    if quantity == "cost_savings":
        if mv.energy_price is None:
            raise MissingInput("settings.mv.energy_price_per_kWh is not set")
        factor, unit = mv.energy_price, row.unit.replace("{currency}", mv.currency)
    records = []
    for run in runs:
        for series_id, model_id, frame in _groups(run):
            identity = _identity(run, series_id, model_id, baseline_run_id=run.selection.baseline,
                                 resolution=_resolution(frame))
            if quantity == "normalised_baseline":
                predicted = frame.predicted_energy_kWh
                coverage = float(predicted.notna().mean()) if len(frame) else 0.0
                status = "complete" if coverage == 1 else "partial_coverage"
                records.append(record(row, "building", unit, float(predicted.sum()), status, coverage=coverage,
                                      **identity))
                continue
            support = _eligible(frame)
            baseline = float(support.predicted_energy_kWh.sum())
            savings = baseline - float(support.observed_energy_kWh.sum())
            coverage = len(support) / len(frame) if len(frame) else 0.0
            if quantity == "savings_percent":
                value = 100.0 * savings / baseline if baseline > 0 else math.nan
                status = "complete" if baseline > 0 else "undefined_zero_baseline"
            else:
                value, status = savings * factor, "complete"
            records.append(record(row, "building", unit, value, status, coverage=coverage, **identity))
    return records
