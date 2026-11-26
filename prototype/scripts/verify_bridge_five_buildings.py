"""Verification of the bridge calibration (B1-B7) on the five documented buildings (session 6).

Evidence tooling, not a pytest file (runtime about an hour with several workers). The five
buildings of the five-building comparison (``comparison_report.md``; Test buildings 1-5 =
ids 1, 18, 19, 20, 21, ``configs/existing_dataset_setup.json``) get known truths, regenerated at
the version under test. Scenarios V1-V5 of ``implementation_plan_bridge_b1_b7_20261118.md``
section 8A are run and checked against the acceptance stated there. This is synthetic
verification: no measured building data are involved.

Usage::

    python scripts/verify_bridge_five_buildings.py --work C:/t/s6/work \
        --evidence reports/bridge_verification_20261119 --workers 8 [--scenarios V1,V2] [--buildings 1,18]

``--work`` holds the forward and calibration runs (large); ``--evidence`` receives the
configurations, one card per calibration, ``summary.csv``, ``acceptance.json``, ``summary.md``
and ``validation.json``. An existing work folder is reused (truths and finished calibrations are
not rerun), so an interrupted campaign can be continued.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import shutil
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
SETUP = REPO / "configs" / "existing_dataset_setup.json"
EPW = REPO / "data" / "examples" / "ITA_Venezia-Tessera.161050_IGDG.epw"
REFERENCE_YEAR = 2023
YEARS = {2021: 21, 2022: 22}                 # synthetic measured years and their seeds (same for all buildings)
HOLDOUT = ["2022-11", "2022-12"]             # the last two heating months of the second year
CLOCK = {"convention": "standard", "timezone": "Etc/GMT-1"}
ACCEPTANCE = dict(maximum_abs_NMBE_pct=5, maximum_CV_RMSE_pct=15, minimum_holdout_months=2)
TRUTH = {"infiltration_ach": 0.8, "heating_setpoint_C": 21.0}
BUILDINGS = {"1": "Test building 1", "18": "Test building 2", "19": "Test building 3", "20": "Test building 4",
             "21": "Test building 5"}
GAS = dict(carrier="natural_gas", meter_boundary_id="natural_gas_import")
ELECTRIC = dict(carrier="electricity", meter_boundary_id="electricity_gross_consumption")
METERS = {"1": GAS, "18": GAS, "19": ELECTRIC, "20": GAS, "21": GAS}
COLUMNS = {"natural_gas": "imported_natural_gas_kWh", "electricity": "gross_electricity_kWh"}
REPRESENTATIONS = {"21": "native_single_zone"}
# comparison_report.md section 3 (2026-09-17): annual heating, candidate minus Monthly_SS, % of Monthly_SS
DOCUMENTED_HEATING_PCT = {"1": {"5R1C": -4.90, "7R2C": -0.55}, "18": {"5R1C": -6.79, "7R2C": 0.63},
                          "19": {"5R1C": -1.41, "7R2C": 3.37}, "20": {"5R1C": 1.92, "7R2C": 5.63},
                          "21": {"5R1C": 3.12, "7R2C": 5.52}}
BASE_PARAMETERS = [dict(name="infiltration_ach", low=0.2, high=1.5, start=0.4),
                   dict(name="heating_setpoint_C", low=17.0, high=24.0, start=19.5)]
FLOW = dict(name="ventilation_flow_scale", low=0.5, high=2.0, start=1.0)
DHW = dict(name="dhw_scale", low=0.5, high=2.0, start=1.0)
V5_BUILDINGS = ("1", "18", "20", "21")       # gas meters (DHW on the meter) with an AHU coil
AHU_TRUTH = dict(TRUTH, ventilation_flow_scale=1.3)
NOISE = 0.03
V1_SEEDS = 20
# acceptance of the brief
TOL_IDENTITY = {"infiltration_ach": 1e-3, "heating_setpoint_C": 0.01}       # session 1
TOL_B4 = {"infiltration_ach": 0.02, "heating_setpoint_C": 0.10}             # session 4
TOL_X8 = {"infiltration_ach": 0.03, "heating_setpoint_C": 0.15}             # analysis X-8
TOL_FLOW = 0.005                                                            # AHU addendum C2
TRUTHS = {  # id: (engine, model, overrides)
    "mss": ("Monthly_SS", None, TRUTH),
    "doc": ("Monthly_SS", None, {}),
    "r5": ("Dynamic_RC", "5R1C", TRUTH),
    "r7": ("Dynamic_RC", "7R2C", TRUTH),
    "mss_ahu": ("Monthly_SS", None, AHU_TRUTH),
    "r5_ahu": ("Dynamic_RC", "5R1C", AHU_TRUTH),
}


def label(engine: str, model) -> str:
    return f"Dynamic_RC {model}" if engine == "Dynamic_RC" and model else engine


# --------------------------------------------------------------------------------------------- #
# weather and truths
# --------------------------------------------------------------------------------------------- #
def synthetic_year(path: Path, year: int, seed: int) -> Path:
    """The example EPW with seeded monthly and AR(1) daily temperature anomalies and monthly solar factors
    (the perturbation of the bridge tests and of the 18 November analysis)."""
    if path.is_file():
        return path
    lines = EPW.read_text(encoding="latin-1").splitlines(keepends=True)
    header, data = lines[:8], lines[8:]
    rng = np.random.default_rng(seed)
    month_dt, month_solar = rng.normal(0.0, 1.2, 12), rng.uniform(0.85, 1.15, 12)
    daily = np.zeros(365)
    for day in range(365):
        daily[day] = (0.7 * daily[day - 1] if day else 0.0) + rng.normal(0.0, 1.5 * np.sqrt(1 - 0.49))
    out = []
    for index, line in enumerate(data):
        body = line.rstrip("\r\n")
        fields = body.split(",")
        month = int(fields[1]) - 1
        shift = month_dt[month] + daily[index // 24]
        fields[0] = str(year)
        fields[6] = f"{float(fields[6]) + shift:.1f}"
        fields[7] = f"{float(fields[7]) + shift:.1f}"
        for k in (13, 14, 15):
            fields[k] = f"{float(fields[k]) * month_solar[month]:.0f}"
        out.append(",".join(fields) + line[len(body):])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(header) + "".join(out), encoding="latin-1", newline="")
    return path


def monthly_means(epw: Path, year: int, path: Path) -> Path:
    rows = [line.split(",") for line in epw.read_text(encoding="latin-1").splitlines()[8:]]
    frame = pd.DataFrame(dict(month=[int(r[1]) for r in rows], t=[float(r[6]) for r in rows]))
    means = frame.groupby("month").t.mean()
    pd.DataFrame(dict(period=[f"{year}-{m:02d}" for m in means.index], temperature_C=means.to_numpy())).to_csv(
        path, index=False)
    return path


def weather(work: Path) -> dict:
    out = {y: synthetic_year(work / "weather" / f"y{y}.epw", y, seed) for y, seed in YEARS.items()}
    out[REFERENCE_YEAR] = EPW
    return out


def truth_task(work: str, key: str, year: int, epw: str, extra: dict | None = None, tag: str | None = None) -> str:
    """One forward run of the whole setup; returns the energy folder."""
    from dt_prototype.calibration_bridge import extract as ex
    from dt_prototype.preparation import load_setup
    engine, model, values = TRUTHS[key]
    folder = Path(work) / "truths" / f"{tag or key}_{year}"
    if (folder / "energy" / "manifest.json").is_file():
        return str(folder / "energy")
    if folder.exists():
        shutil.rmtree(folder)
    overrides = dict(values, **(extra or {}), weather_epw=epw, calendar_year=year)
    return str(ex.energy_run(load_setup(SETUP), overrides, folder, engine, model))


def truth_rows(work: Path, key: str, year: int, building: str, tag: str | None = None) -> pd.DataFrame:
    engine, model, _ = TRUTHS[key]
    monthly = pd.read_csv(work / "truths" / f"{tag or key}_{year}" / "energy" / "energy_monthly.csv",
                          dtype={"building_id": str, "period_id": str})
    rows = monthly[(monthly.building_id == building) & (monthly.model == label(engine, model))
                   & (monthly.representation == REPRESENTATIONS.get(building, "sum_of_independent_zones"))]
    if len(rows) != 12:
        raise ValueError(f"truth {key} {year} building {building}: {len(rows)} months")
    return rows.sort_values("period_id").reset_index(drop=True)


def observations(work: Path, key: str, building: str, noise: float, seed: int) -> Path:
    path = work / "observations" / f"{key}_{building}_n{int(round(noise * 100))}_s{seed}.csv"
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    column = COLUMNS[METERS[building]["carrier"]]
    rng = np.random.default_rng(10_000 + 100 * seed + int(building))
    rows = []
    for year in YEARS:
        for item in truth_rows(work, key, year, building).itertuples():
            value = float(getattr(item, column))
            if noise:
                value *= 1.0 + noise * rng.standard_normal()
            start = pd.Timestamp(item.period_id + "-01")
            rows.append(dict(series_id=f"{building}/meter", interval_start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                             interval_end=(start + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%dT%H:%M:%S"),
                             energy_kWh=repr(value)))
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


# --------------------------------------------------------------------------------------------- #
# calibration tasks
# --------------------------------------------------------------------------------------------- #
def tasks(scenarios: set, buildings: list) -> list[dict]:
    out = []

    def add(scenario, variant, building, truth, engine="Monthly_SS", model=None, parameters=None, noise=0.0, seed=0,
            periods="two", bridge=None, budget=12, expected=None, retrofit=False):
        out.append(dict(id=f"{scenario}_{variant}_b{building}" + (f"_s{seed}" if noise else ""), scenario=scenario,
                        variant=variant, building=building, truth=truth, engine=engine, model=model,
                        parameters=parameters or copy.deepcopy(BASE_PARAMETERS), noise=noise, seed=seed,
                        periods=periods, bridge=dict(dict(meter_efficiency_relative_sd=0.0), **(bridge or {})),
                        budget=budget, expected=expected, retrofit=retrofit))
    for b in buildings:
        if "V1" in scenarios:
            add("V1", "noise_free", b, "mss", expected=TRUTH)
            for s in range(V1_SEEDS):
                add("V1", "noisy", b, "mss", noise=NOISE, seed=s, expected=TRUTH)
        if "V1W" in scenarios:   # diagnostic (not in the brief): V1 noisy with the noise model's own weighting
            for s in range(V1_SEEDS):
                add("V1W", "noisy_wls_relative", b, "mss", noise=NOISE, seed=s, expected=TRUTH,
                    bridge=dict(weighting="wls_relative", relative_meter_sd=NOISE))
        if "V2" in scenarios:
            add("V2", "documented", b, "doc", noise=NOISE, seed=0)
        if "V3" in scenarios:
            add("V3a", "r5_truth", b, "r5", bridge=dict(consistency="off"), expected=TRUTH)
            add("V3a", "r7_truth", b, "r7", bridge=dict(consistency="off"), expected=TRUTH)
            add("V3b", "r5_b4", b, "r5", engine="Dynamic_RC", model="5R1C", budget=40, expected=TRUTH)
            add("V3c", "r7_truth_r5_b4", b, "r7", engine="Dynamic_RC", model="5R1C", budget=40, expected=TRUTH)
        if "V4" in scenarios:
            add("V4a", "one_year", b, "mss", noise=NOISE, seed=0, periods="one", expected=TRUTH)
            add("V4b", "monthly_mean_year", b, "mss", periods="mean", expected=TRUTH)
            add("V4c", "meter_efficiency", b, "mss", bridge=dict(meter_efficiency_relative_sd=0.05), expected=TRUTH)
        if "V5" in scenarios and b in V5_BUILDINGS:
            for truth, engine, model, budget in (("mss_ahu", "Monthly_SS", None, 16), ("r5_ahu", "Dynamic_RC", "5R1C", 40)):
                for noise in (0.0, NOISE):
                    tag = "n0" if not noise else "n3"
                    for variant, parameters in (
                            ("O1", copy.deepcopy(BASE_PARAMETERS)),
                            ("O2", copy.deepcopy(BASE_PARAMETERS) + [dict(FLOW)]),
                            ("O2p", copy.deepcopy(BASE_PARAMETERS) + [dict(FLOW, prior=dict(mean=1.0, sd=0.2))]),
                            ("O2d", copy.deepcopy(BASE_PARAMETERS) + [dict(FLOW), dict(DHW)])):
                        add("V5", f"{truth}_{variant}_{tag}", b, truth, engine=engine, model=model,
                            parameters=parameters, noise=noise, seed=0, budget=budget,
                            expected=dict(AHU_TRUTH, dhw_scale=1.0), retrofit=True)
    return out


def config_for(task: dict, work: Path, years: dict) -> dict:
    building = task["building"]
    meta = dict(source_type="simulated", source_id=f"truth_{task['truth']}", building_id=building, **METERS[building])
    if task["periods"] == "one":
        periods = [dict(year=2022, weather=dict(epw=str(years[2022])))]
    elif task["periods"] == "mean":
        means = monthly_means(years[2022], 2022, work / "weather" / "means_2022.csv")
        periods = [dict(year=2021, weather=dict(epw=str(years[2021]))),
                   dict(year=2022, weather=dict(monthly_mean_csv=str(means)))]
    else:
        periods = [dict(year=y, weather=dict(epw=str(years[y]))) for y in YEARS]
    return dict(schema_version="1.0", calibration_id=task["id"], method="bridge", setup=str(SETUP),
                engine=task["engine"], diagnostics="core",
                representation=REPRESENTATIONS.get(building, "sum_of_independent_zones"),
                measured=dict(observations=str(observations(work, task["truth"], building, task["noise"], task["seed"])),
                              clock=CLOCK, series={f"{building}/meter": meta}),
                periods=periods, parameters=task["parameters"], objective="bridge_least_squares",
                budget=task["budget"], holdout_months=HOLDOUT, tolerance_pct=1.0, acceptance=ACCEPTANCE,
                bridge=task["bridge"], **({"model": task["model"]} if task["model"] else {}))


def _read(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _reference_meter(work: Path, key: str, building: str, tag: str | None = None) -> float:
    column = COLUMNS[METERS[building]["carrier"]]
    return float(truth_rows(work, key, REFERENCE_YEAR, building, tag)[column].sum())


def _truth_lumped(work: Path, key: str, building: str) -> dict:
    """The truth's own prepared lumped values on the reference year (the bridge balance of the truth's inputs)."""
    from dt_prototype.calibration_bridge import extract as ex
    from dt_prototype.preparation import load_setup
    _, _, values = TRUTHS[key]
    period = ex.Period(REFERENCE_YEAR, "epw", EPW, EPW, {})
    prepared = ex.Workspace(load_setup(SETUP), building, work / "lumped_truth" / f"{key}_{building}").prepare(values, period)
    lumped = ex.lumped(prepared)
    return dict(H_heating_full_W_K=lumped["H_heating_full_W_K"], balance_temperature_C=lumped["balance_temperature_C"])


def _retrofit(task: dict, out: Path, estimate: dict, work: Path) -> dict:
    """Heat-recovery upgrade 0.6 -> 0.8 on the reference year at the calibrated parameters (calibrated engine)."""
    from dt_prototype.calibration_bridge import extract as ex
    from dt_prototype.preparation import load_setup
    column = COLUMNS[METERS[task["building"]]["carrier"]]
    values = dict(estimate)
    energy = {}
    for eta in (0.6, 0.8):
        run = ex.energy_run(load_setup(SETUP), dict(values, ahu_heat_recovery_eff=eta), out / f"retrofit_{eta}",
                            task["engine"], task["model"])
        rows = ex.run_rows(run, task["building"], label(task["engine"], task["model"]),
                           REPRESENTATIONS.get(task["building"], "sum_of_independent_zones"))
        energy[eta] = float(rows[column].sum())
    truth = {eta: _reference_meter(work, task["truth"], task["building"], tag=f"{task['truth']}_hr{eta}")
             for eta in (0.6, 0.8)}
    saving, truth_saving = energy[0.6] - energy[0.8], truth[0.6] - truth[0.8]
    return dict(saving_kWh=saving, truth_saving_kWh=truth_saving,
                saving_error_pct=100.0 * (saving - truth_saving) / truth_saving if truth_saving else math.nan)


def write_config(task: dict, work: Path, years: dict) -> None:
    """Configuration and its observations, written before the workers start (shared files are not raced)."""
    folder = work / "calibrations" / task["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "calibration.json").write_text(json.dumps(config_for(task, work, years), indent=2), encoding="utf-8")


def run_task(task: dict, work: str, evidence: str) -> dict:
    from dt_prototype import calibration as cal
    work, evidence = Path(work), Path(evidence)
    folder = work / "calibrations" / task["id"]
    out = folder / "out"
    result = dict(id=task["id"], scenario=task["scenario"], variant=task["variant"], building=task["building"],
                  test_building=BUILDINGS[task["building"]], truth=task["truth"], engine=label(task["engine"], task["model"]),
                  noise=task["noise"], seed=task["seed"], parameters=[p["name"] for p in task["parameters"]])
    started = time.time()
    try:
        if not (out / "manifest.json").is_file() or _read(out / "manifest.json").get("status") != "complete":
            if out.exists():
                shutil.rmtree(out)
            cal.calibrate(folder / "calibration.json", out)
        result.update(_summarise(task, out, work))
        if task["retrofit"]:
            result.update(_retrofit(task, folder, result["estimate"], work))
        result["status"] = "complete"
    except Exception as error:   # reported, never hidden
        result.update(status="failed", error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()[-3000:])
    result["runtime_s"] = time.time() - started
    _store(task, folder, out, result, work, evidence)
    return result


def _summarise(task: dict, out: Path, work: Path) -> dict:
    manifest = _read(out / "manifest.json")
    estimate = _read(out / "bridge" / "estimate.json")
    holdout = _read(out / "holdout.json")
    checks = _read(out / "bridge" / "checks.json")
    reference = _read(out / "bridge" / "reference_annual.json")
    names = estimate["parameters"]
    meter = reference["annual"][f"{task['building']}/meter"]
    truth_reference = _reference_meter(work, task["truth"], task["building"])
    row = dict(estimate=estimate["estimate"], standard_error=estimate["standard_error"],
               correlation=estimate["correlation"][0][1] if len(names) > 1 else None,
               condition_number=estimate["condition_number"], dof=estimate["dof"], rows=estimate["rows"],
               stop_reason=estimate["stop_reason"],
               type_b_half_range=(estimate["type_b_meter_efficiency"] or {}).get("half_range"),
               information_share=estimate["information_share_no_zone_heating"],
               flags=sorted({c["code"] for c in checks}), holdout_outcome=holdout["outcome"],
               holdout_reasons=holdout.get("reasons"),
               train_cv_rmse_pct=holdout["training"]["cv_rmse_pct"], train_nmbe_pct=holdout["training"]["nmbe_pct"],
               holdout_cv_rmse_pct=holdout["holdout"]["cv_rmse_pct"], holdout_nmbe_pct=holdout["holdout"]["nmbe_pct"],
               forward_runs=manifest["forward_runs"], budget=manifest["budget"],
               reference_meter_kWh=meter["value_kWh"], reference_truth_kWh=truth_reference,
               reference_error_pct=100.0 * (meter["value_kWh"] - truth_reference) / truth_reference,
               reference_combined_95_kWh=meter["combined_95_kWh"], reference_statistical_95_kWh=meter["statistical_95_kWh"],
               reference_meter_efficiency_u_kWh=meter["meter_efficiency_u_kWh"],
               reference_useful_efficiency_u_kWh=reference["annual"]["useful_heating_kWh"]["meter_efficiency_u_kWh"],
               lumped_reference={k: v.get("value") for k, v in reference["lumped"].items()},
               consistency=estimate.get("consistency"),
               covariance_method=estimate.get("covariance_method"),
               holdout_band=(_read(out / "bridge" / "holdout_band.json") if (out / "bridge" / "holdout_band.json").is_file()
                             else {}).get("status"),
               rows_by_reason=manifest["method_details"].get("rows_by_reason"))
    band = meter["combined_95_kWh"] or meter["statistical_95_kWh"]
    row["truth_in_reference_band"] = None if band is None else bool(band[0] <= truth_reference <= band[1])
    expected = task["expected"]
    if expected:
        bias = {n: estimate["estimate"][n] - expected[n] for n in names if n in expected}
        row["bias"] = bias
        if all(n in expected for n in names):
            d = np.array([bias[n] for n in names])
            covariance = np.array(estimate["covariance"])
            try:
                distance = float(d @ np.linalg.solve(covariance, d))
            except np.linalg.LinAlgError:
                distance = math.inf
            row["joint_distance"] = distance
            row["joint_limit"] = len(names) * estimate["joint_95"]["f_quantile"]
            row["truth_in_joint_region"] = bool(distance <= row["joint_limit"])
    if task["scenario"] == "V2":
        row["lumped_truth"] = _truth_lumped(work, "doc", task["building"])
    rows = pd.read_csv(out / "bridge" / "rows.csv", dtype={"period": str})
    ahu_only = rows[(rows.reason == "used") & rows.no_zone_heating.astype(bool)]
    row["ahu_only_months"] = int(len(ahu_only))
    row["ahu_only_max_abs_std_residual"] = float(ahu_only.standardised_residual.abs().max()) if len(ahu_only) else None
    return row


def _scrub(text: str, work: Path) -> str:
    for root, name in ((REPO, "<repository>"), (work, "<work>")):
        for value in (str(root), str(root).replace("\\", "\\\\"), str(root).replace("\\", "/")):
            text = text.replace(value, name)
    return text


def _store(task: dict, folder: Path, out: Path, result: dict, work: Path, evidence: Path) -> None:
    target = evidence / "runs" / task["id"]
    target.mkdir(parents=True, exist_ok=True)
    for source, name in ((folder / "calibration.json", "calibration.json"), (out / "calibration_card.md", "calibration_card.md"),
                         (out / "calibration_card.json", "calibration_card.json")):
        if source.is_file():
            (target / name).write_text(_scrub(source.read_text(encoding="utf-8"), work), encoding="utf-8", newline="\n")
    (target / "result.json").write_text(_scrub(json.dumps(result, indent=2, default=str), work) + "\n",
                                        encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------------------------- #
# acceptance
# --------------------------------------------------------------------------------------------- #
def _within(bias: dict, tolerance: dict) -> bool:
    return all(abs(bias[n]) <= tolerance[n] for n in tolerance if n in bias)


def _truth_model(result: dict) -> str:
    return "5R1C" if result["truth"].startswith("r5") else "7R2C"


def acceptance(results: list[dict]) -> dict:
    frame = [r for r in results if r.get("status") == "complete"]
    failed = [dict(id=r["id"], error=r.get("error")) for r in results if r.get("status") != "complete"]
    by = lambda scenario, variant=None: [r for r in frame if r["scenario"] == scenario  # noqa: E731
                                         and (variant is None or r["variant"].startswith(variant))]
    out = dict(failed_runs=failed)
    # V1
    v1 = by("V1", "noise_free")
    noisy = by("V1", "noisy")
    if v1 or noisy:
        coverage = float(np.mean([r["truth_in_joint_region"] for r in noisy])) if noisy else None
        out["V1"] = dict(
            noise_free={r["building"]: dict(bias=r["bias"], within_session_1=_within(r["bias"], TOL_IDENTITY))
                        for r in v1},
            noise_free_pass=all(_within(r["bias"], TOL_IDENTITY) for r in v1),
            noisy_runs=len(noisy), joint_region_coverage=coverage,
            coverage_pass=None if coverage is None else bool(0.88 <= coverage <= 1.0),
            coverage_by_building={b: float(np.mean([r["truth_in_joint_region"] for r in noisy if r["building"] == b]))
                                  for b in sorted({r["building"] for r in noisy})},
            holdout_accepted=float(np.mean([r["holdout_outcome"] == "accepted" for r in noisy])) if noisy else None,
            holdout_failures=[dict(id=r["id"], reasons=r["holdout_reasons"]) for r in noisy
                              if r["holdout_outcome"] != "accepted"],
            reference_band_coverage=float(np.mean([bool(r["truth_in_reference_band"]) for r in noisy])) if noisy else None,
            holdout_band_consistent=float(np.mean([r.get("holdout_band") == "consistent" for r in noisy])) if noisy else None,
            covariance_method=sorted({str(r.get("covariance_method")) for r in noisy}),
            excluded_month_misfit_flags=sum("excluded_month_misfit" in r["flags"] for r in noisy + v1),
            acceptance="noise-free: session 1 tolerances (1e-3 ach, 0.01 K); noisy: joint 95 % coverage 0.88-1.0 "
                       "over the runs; holdout accepted (NMBE 5 %, CV(RMSE) 15 %)")
    v1w = by("V1W")
    if v1w:
        out["V1W"] = dict(
            runs=len(v1w), joint_region_coverage=float(np.mean([r["truth_in_joint_region"] for r in v1w])),
            coverage_by_building={b: float(np.mean([r["truth_in_joint_region"] for r in v1w if r["building"] == b]))
                                  for b in sorted({r["building"] for r in v1w})},
            holdout_accepted=float(np.mean([r["holdout_outcome"] == "accepted" for r in v1w])),
            note="diagnostic: weighting wls_relative with relative_meter_sd = the 3 % noise of the truth")
    v2 = by("V2")
    if v2:
        out["V2"] = {r["building"]: dict(
            training_within_g14=bool(abs(r["train_nmbe_pct"]) <= 5 and r["train_cv_rmse_pct"] <= 15),
            holdout=r["holdout_outcome"],
            estimate=r["estimate"],
            H_difference_pct=100.0 * (r["lumped_reference"]["H_heating_full_W_K"] / r["lumped_truth"]["H_heating_full_W_K"] - 1),
            balance_difference_K=r["lumped_reference"]["balance_temperature_C"] - r["lumped_truth"]["balance_temperature_C"]
            if r["lumped_reference"]["balance_temperature_C"] is not None and r["lumped_truth"]["balance_temperature_C"]
            is not None else None,
            reference_error_pct=r["reference_error_pct"], truth_in_reference_band=r["truth_in_reference_band"])
            for r in v2}
    v3a = by("V3a")
    if v3a:
        out["V3a"] = {f"{r['building']}_{r['variant']}": dict(
            bias=r["bias"], reference_error_pct=r["reference_error_pct"],
            documented_engine_heating_pct=DOCUMENTED_HEATING_PCT[r["building"]][_truth_model(r)],
            below_documented_spread=bool(abs(r["reference_error_pct"])
                                         < abs(DOCUMENTED_HEATING_PCT[r["building"]][_truth_model(r)])),
            train_cv_rmse_pct=r["train_cv_rmse_pct"], holdout=r["holdout_outcome"],
            season_start_flagged="excluded_month_residual" in r["flags"], flags=r["flags"]) for r in v3a}
    v3b = by("V3b")
    if v3b:
        out["V3b"] = {r["building"]: dict(bias=r["bias"], within_session_4=_within(r["bias"], TOL_B4),
                                          consistency=r["consistency"], forward_runs=r["forward_runs"],
                                          runtime_s=r["runtime_s"]) for r in v3b}
        out["V3b_pass"] = all(_within(r["bias"], TOL_B4) for r in v3b)
    v3c = by("V3c")
    if v3c:
        out["V3c"] = {r["building"]: dict(
            bias=r["bias"], reference_error_pct=r["reference_error_pct"],
            documented_5R1C_minus_7R2C_heating_pct=DOCUMENTED_HEATING_PCT[r["building"]]["5R1C"]
            - DOCUMENTED_HEATING_PCT[r["building"]]["7R2C"], flags=r["flags"]) for r in v3c}
    v4 = {s: by(s) for s in ("V4a", "V4b", "V4c")}
    if any(v4.values()):
        v1_seed0 = {r["building"]: r for r in noisy if r["seed"] == 0}
        out["V4a"] = {r["building"]: dict(
            standard_error=r["standard_error"],
            ratio_to_two_years={n: r["standard_error"][n] / v1_seed0[r["building"]]["standard_error"][n]
                                for n in r["standard_error"]} if r["building"] in v1_seed0 else None,
            rows=r["rows"], holdout=r["holdout_outcome"]) for r in v4["V4a"]}
        out["V4b"] = {r["building"]: dict(bias=r["bias"], within_x8=_within(r["bias"], TOL_X8),
                                          weather_flag="weather_approximation" in r["flags"]) for r in v4["V4b"]}
        out["V4b_pass"] = all(_within(r["bias"], TOL_X8) and "weather_approximation" in r["flags"] for r in v4["V4b"])
        out["V4c"] = {r["building"]: dict(
            type_b_half_range=r["type_b_half_range"],
            reference_meter_u_pct=100.0 * r["reference_meter_efficiency_u_kWh"] / r["reference_meter_kWh"],
            reference_useful_u_kWh=r["reference_useful_efficiency_u_kWh"],
            meter_much_smaller=bool(r["reference_meter_efficiency_u_kWh"] < 0.2 * r["reference_useful_efficiency_u_kWh"]))
            for r in v4["V4c"]}
    v5 = by("V5")
    if v5:
        out["V5"] = {r["id"]: dict(
            estimate=r["estimate"], bias=r.get("bias"), standard_error=r["standard_error"],
            flow_recovered=None if "ventilation_flow_scale" not in r["estimate"] else
            bool(abs(r["estimate"]["ventilation_flow_scale"] - 1.3) <= TOL_FLOW),
            ahu_only_months=r["ahu_only_months"], ahu_only_max_abs_std_residual=r["ahu_only_max_abs_std_residual"],
            flags=r["flags"], information_share=r["information_share"],
            saving_kWh=r.get("saving_kWh"), truth_saving_kWh=r.get("truth_saving_kWh"),
            saving_error_pct=r.get("saving_error_pct"), holdout=r["holdout_outcome"]) for r in v5}
        out["V5_O1_misfit_flagged"] = {r["id"]: "excluded_month_misfit" in r["flags"] for r in v5 if "_O1_" in r["id"]}
        out["V5_consistency_warning"] = {r["id"]: [f for f in r["flags"] if f.startswith("consistency_")]
                                         for r in v5 if r["truth"] == "r5_ahu"}
        flow_checks = [r for r in v5 if r["truth"] == "mss_ahu" and r["variant"].endswith("O2_n0")]
        out["V5_flow_recovery_pass"] = all(abs(r["estimate"]["ventilation_flow_scale"] - 1.3) <= TOL_FLOW
                                           for r in flow_checks) if flow_checks else None
    return out


def summary_rows(results: list[dict]) -> pd.DataFrame:
    rows = []
    for r in results:
        base = dict(id=r["id"], scenario=r["scenario"], variant=r["variant"], building=r["building"],
                    test_building=r["test_building"], truth=r["truth"], engine=r["engine"], noise=r["noise"],
                    seed=r["seed"], status=r["status"], runtime_s=round(r["runtime_s"], 1))
        if r["status"] == "complete":
            for n, v in r["estimate"].items():
                base[f"est_{n}"] = v
                base[f"se_{n}"] = r["standard_error"][n]
                if r.get("bias") and n in r["bias"]:
                    base[f"bias_{n}"] = r["bias"][n]
                if r.get("type_b_half_range"):
                    base[f"typeB_{n}"] = r["type_b_half_range"].get(n)
            base.update(correlation=r["correlation"], condition_number=r["condition_number"],
                        flags=";".join(r["flags"]), holdout=r["holdout_outcome"],
                        train_cv_rmse_pct=r["train_cv_rmse_pct"], train_nmbe_pct=r["train_nmbe_pct"],
                        holdout_cv_rmse_pct=r["holdout_cv_rmse_pct"], holdout_nmbe_pct=r["holdout_nmbe_pct"],
                        reference_error_pct=r["reference_error_pct"], truth_in_reference_band=r["truth_in_reference_band"],
                        truth_in_joint_region=r.get("truth_in_joint_region"), forward_runs=r["forward_runs"],
                        documented_5R1C_heating_pct=DOCUMENTED_HEATING_PCT[r["building"]]["5R1C"],
                        documented_7R2C_heating_pct=DOCUMENTED_HEATING_PCT[r["building"]]["7R2C"],
                        saving_error_pct=r.get("saving_error_pct"))
        else:
            base["error"] = r.get("error")
        rows.append(base)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------------------------- #
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--scenarios", default="V1,V2,V3,V4,V5")
    parser.add_argument("--buildings", default=",".join(BUILDINGS))
    args = parser.parse_args(argv)
    work, evidence = args.work.resolve(), args.evidence.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    scenarios = set(args.scenarios.split(","))
    buildings = [b for b in args.buildings.split(",") if b]
    started = time.time()
    years = weather(work)
    # ---- truths: every truth on both measured years and the reference year; AHU truths also with eta 0.6 / 0.8 ----
    needed = {"mss"} if scenarios & {"V1", "V1W", "V4"} else set()
    needed |= {"doc"} if "V2" in scenarios else set()
    needed |= {"mss", "r5", "r7"} if "V3" in scenarios else set()
    needed |= {"mss_ahu", "r5_ahu"} if "V5" in scenarios else set()
    jobs = [(str(work), key, y, str(epw)) for key in sorted(needed) for y, epw in years.items()]
    retrofit_jobs = [(str(work), key, REFERENCE_YEAR, str(EPW), dict(ahu_heat_recovery_eff=eta), f"{key}_hr{eta}")
                     for key in sorted(needed & {"mss_ahu", "r5_ahu"}) for eta in (0.6, 0.8)]
    truth_started = time.time()
    with ProcessPoolExecutor(args.workers) as pool:
        for future in as_completed([pool.submit(truth_task, *job) for job in jobs + retrofit_jobs]):
            future.result()
    truth_runtime = time.time() - truth_started
    print(f"truths: {len(jobs) + len(retrofit_jobs)} runs in {truth_runtime:.0f} s", flush=True)
    todo = sorted(tasks(scenarios, buildings), key=lambda task: task["engine"] != "Dynamic_RC")   # long runs first
    for task in todo:
        write_config(task, work, years)
    print(f"{len(todo)} calibrations with {args.workers} workers", flush=True)
    results = []
    with ProcessPoolExecutor(args.workers) as pool:
        futures = {pool.submit(run_task, task, str(work), str(evidence)): task for task in todo}
        for index, future in enumerate(as_completed(futures), 1):
            result = future.result()
            results.append(result)
            print(f"[{index}/{len(todo)}] {result['id']}: {result['status']} ({result['runtime_s']:.0f} s)"
                  + (f" {result.get('error')}" if result["status"] != "complete" else ""), flush=True)
    # previously finished runs of other scenarios stay in the evidence folder; merge them for the summary
    for path in sorted((evidence / "runs").glob("*/result.json")):
        data = _read(path)
        if data["id"] not in {r["id"] for r in results}:
            results.append(data)
    results.sort(key=lambda r: r["id"])
    summary_rows(results).to_csv(evidence / "summary.csv", index=False)
    accepted = acceptance(results)
    runtime = {}
    for r in results:
        runtime.setdefault(r["scenario"], []).append(r["runtime_s"])
    validation = dict(
        date=time.strftime("%Y-%m-%d"), scope="bridge calibration verification on the five documented buildings "
        "(synthetic truths; not empirical validation)", setup="configs/existing_dataset_setup.json",
        buildings=BUILDINGS, reference_year=REFERENCE_YEAR, measured_years=sorted(YEARS), holdout=HOLDOUT,
        noise=NOISE, calibrations=len(results), failed=len([r for r in results if r["status"] != "complete"]),
        truth_runs=len(jobs) + len(retrofit_jobs), truth_runtime_s=truth_runtime,
        runtime_per_scenario_s={k: dict(runs=len(v), mean=float(np.mean(v)), total=float(np.sum(v)))
                                for k, v in runtime.items()},
        wall_time_s=time.time() - started, workers=args.workers)
    (evidence / "acceptance.json").write_text(json.dumps(accepted, indent=2, default=str) + "\n", encoding="utf-8",
                                              newline="\n")
    (evidence / "validation.json").write_text(json.dumps(validation, indent=2, default=str) + "\n", encoding="utf-8",
                                              newline="\n")
    print(json.dumps(validation, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
