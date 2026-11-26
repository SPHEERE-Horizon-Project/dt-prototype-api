"""Existing 5P facade, one batched subprocess boundary for OpenDSM, and the backend table."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from .data import BACKENDS, keys, load_json, monthly


def fivep(dataset, sid, options, payload=None):
    from dt_prototype.Monthly_SS_simplified.five_parameter import FiveParameterConfig, FiveParameterFit, fit_five_parameter

    data = monthly(dataset, sid)
    train = data[data.split.eq("train") & data.quality.eq("valid") & data.energy_kWh.notna()]
    if options.get('humidity',{}).get('enabled',False) or (payload or {}).get('humidity_signature'):
        from .humidity_signature import fit_signature,predict_signature
        if payload is None:
            payload=fit_signature(train,options['humidity'],options.get('fit'))
            payload.update(temperature_min_C=float(train.temperature_C.min()),temperature_max_C=float(train.temperature_C.max()))
        data['predicted_energy_kWh']=predict_signature(data,payload)
        data['prediction_reason']=np.where((data.temperature_C<payload['temperature_min_C'])|(data.temperature_C>payload['temperature_max_C']),'temperature_extrapolation','ok')
        data['native_uncertainty']=np.nan
        return data,payload
    if payload is None:
        fit = fit_five_parameter(train.temperature_C, train.energy_kWh/train.days,
                                 FiveParameterConfig(**options.get("fit", {})))
        payload = {"parameters": asdict(fit), "temperature_min_C": float(train.temperature_C.min()),
                   "temperature_max_C": float(train.temperature_C.max()),
                   "power_basis": "legacy E/(24*calendar_days); civil elapsed-hour power reported separately"}
    else:
        fit = FiveParameterFit(**payload["parameters"])
    data["predicted_energy_kWh"] = fit.predict_daily_energy(data.temperature_C)*data.days
    outside = (data.temperature_C < payload["temperature_min_C"]) | (data.temperature_C > payload["temperature_max_C"])
    data["prediction_reason"] = np.where(outside, "temperature_extrapolation", "ok")
    data["native_uncertainty"] = np.nan
    return data, payload


def call_worker(tasks, executable, directory, timeout=1800):
    if not executable or not Path(executable).is_file():
        raise ValueError("OpenDSM models require an existing opendsm_python executable; see requirements-opendsm.txt")
    directory = Path(directory)
    response = directory / "response.json"
    request = directory / "request.json"
    request.write_text(json.dumps({"tasks": tasks, "response": str(response)}, indent=2), encoding="utf-8")
    environment = dict(os.environ)
    # Bounded resource use and reproducibility; these affect only the worker.
    environment.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMBA_NUM_THREADS="1")
    worker = Path(__file__).with_name("opendsm_worker.py")
    completed = subprocess.run([str(executable), str(worker), "--request", str(request)], shell=False,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, env=environment)
    (directory / "worker.log").write_text(completed.stdout + "\n" + completed.stderr, encoding="utf-8")
    if completed.returncode != 0 or not response.exists():
        raise RuntimeError(f"OpenDSM worker failed (exit {completed.returncode}); inspect {directory / 'worker.log'}")
    return load_json(response)


# --- Backend table ---------------------------------------------------------------
# One entry per implemented inverse backend: where it runs, how its options are
# checked and how its model id is formed. A main-process backend has a ``run``
# callable; a worker backend is executed by opendsm_worker.py. Adding a backend
# means adding a registry entry (common/solvers.py) and an entry here.

def _fivep_options(options):
    keys(options, {"fit", "humidity"}, "backend options")


def _fivep_model_id(options):
    return "5p_monthly" + ("_humidity" if options.get("humidity", {}).get("enabled", False) else "")


def _worker_options(backend):
    def check(options):
        keys(options, {"variant", "seed", "allow_disqualified"}, "backend options")
        if type(options.get("allow_disqualified", False)) is not bool or type(options.get("seed", 42)) is not int:
            raise ValueError("allow_disqualified must be boolean and seed integer")
        if options.get("variant", "nonsolar") not in {"solar", "nonsolar"}:
            raise ValueError("hourly variant must be solar or nonsolar")
        if backend == "opendsm_billing" and "variant" in options:
            raise ValueError("billing does not use hourly solar/nonsolar variants")
        if backend == "opendsm_daily" and "variant" in options:
            raise ValueError("daily does not use hourly solar/nonsolar variants")
    return check


@dataclass(frozen=True)
class InverseBackend:
    id: str
    runtime: str  # "main" or "worker", as in the method registry
    validate: object  # options -> None, raises ValueError
    model_id: object  # options -> model id
    run: object = None  # main process: (dataset, series_id, options, saved_payload) -> (data, payload)
    monthly_from_hourly: bool = False  # worker input aggregated to months when the series is hourly
    daily_input: bool = False  # worker input is complete local days (data.daily)


INVERSE_BACKENDS = {
    "5p_monthly": InverseBackend("5p_monthly", "main", _fivep_options, _fivep_model_id, run=fivep),
    "opendsm_billing": InverseBackend("opendsm_billing", "worker", _worker_options("opendsm_billing"),
                                      lambda options: "opendsm_billing", monthly_from_hourly=True),
    "opendsm_hourly": InverseBackend("opendsm_hourly", "worker", _worker_options("opendsm_hourly"),
                                     lambda options: "opendsm_hourly_" + options.get("variant", "nonsolar")),
    "opendsm_daily": InverseBackend("opendsm_daily", "worker", _worker_options("opendsm_daily"),
                                    lambda options: "opendsm_daily", daily_input=True),
}
if set(INVERSE_BACKENDS) != BACKENDS:
    raise AssertionError("inverse backend table and method registry disagree")
