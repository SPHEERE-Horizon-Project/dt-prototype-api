"""Regenerate every prepared-input and frozen-reference value of the six monthly workbooks.

Values are produced by the Python source on PYTHONPATH (any version), so the
same tool proves the mapping on an old edition before writing a new one:

    python scripts/workbook_edition/workbook_values.py --config configs/example.json \
        --energy-run <run_Energy_carriers --engine all --zone-mode both output> --out values.json

Output: {"<book>:<sheet>": [{"key": [...], "values": {<header>: value}}]} for
book in {MS, SI, VB} (Monthly_SS, Monthly_SS_simplified, Monthly_SS_VBDD).
Headers are the literal workbook column headers; keys are the identity
columns of each sheet. Only constants are generated; formula cells are not.
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from dt_prototype.common.project import ProjectInputs
from dt_prototype.Monthly_SS.simulation.config import SimulationConfig
from dt_prototype.Monthly_SS_VBDD.model import VBOptions, calculate_month
from dt_prototype.Monthly_SS_VBDD.preprocessing import prepare_building
from dt_prototype.Monthly_SS_VBDD.weather import monthly_weather, temperature_linear_solar

QSS_FIELDS = ["building_id", "days", "outdoor_temp_C", "heating_setpoint_C", "cooling_setpoint_C",
              "H_heating_W_K", "H_cooling_W_K", "heating_offset_W", "cooling_offset_W", "internal_gain_W",
              "solar_gain_W", "capacity_J_K", "H_time_constant_W_K", "heating_enabled", "cooling_enabled",
              "ahu_heating_kWh", "ahu_cooling_kWh"]
VB_MONTHLY = {"Days": "days", "Outdoor °C": "outdoor_temp_C", "Heating H W/K": "H_heating_W_K",
              "Cooling H W/K": "H_cooling_W_K", "Heat offset W": "heating_offset_W",
              "Cool offset W": "cooling_offset_W", "Internal gains W": "internal_gain_W",
              "Net solar gains W": "solar_gain_W", "Heating enabled": "heating_enabled",
              "Cooling enabled": "cooling_enabled", "AHU heating kWh": "ahu_heating_kWh",
              "AHU cooling kWh": "ahu_cooling_kWh"}
VB_REFERENCE = ["hours", "gains_W", "loss_heating_W", "loss_cooling_W", "a", "gamma_heating", "gamma_cooling",
                "eta_heating", "eta_cooling", "effective_H_heating_W_K", "effective_H_cooling_W_K",
                "balance_heating_C", "balance_cooling_C", "heating_degree_days_K_day", "cooling_degree_days_K_day",
                "zone_heating_kWh", "zone_cooling_kWh", "ahu_heating_kWh", "ahu_cooling_kWh", "heating_kWh",
                "cooling_kWh", "average_power_kW"]
VB_VARIANTS = {1: ("monthly_balance", False), 2: ("monthly_balance", True), 3: ("fixed", False), 4: ("fixed", True)}
SCENARIOS = {"MS": {"Monthly QSS": "Monthly_SS"},
             "SI": {"Simplified": "Monthly_SS_simplified"},
             "VB": {"VB monthly": "Monthly_SS_VBDD monthly", "VB linear": "Monthly_SS_VBDD linear",
                    "VB fixed": "Monthly_SS_VBDD fixed"}}
ENERGY_INPUT_FIELDS = ["dhw_kWh", "appliances_kWh", "fans_kWh", "base_auxiliary_kWh", "pv_generation_kWh",
                       "solar_thermal_available_kWh"]


def _plain(value):
    if isinstance(value, bool):
        return int(value)
    if value is None:
        return "n.a."
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite generated value")
    return value


def vbdd_and_qss(district, config):
    rows = [r for b in district.buildings for r in prepare_building(b, district.weather, config)]
    qss = [dict(key=[r.case_id, r.period_id], values={f: _plain(getattr(r, f)) for f in QSS_FIELDS})
           for r in rows if r.representation in ("individual_zone", "native_single_zone")]
    linear_rows, fit = temperature_linear_solar(rows)
    fit = fit.set_index("case_id")
    cases, seen = [], set()
    for r in rows:
        if r.case_id in seen:
            continue
        seen.add(r.case_id)
        f = fit.loc[r.case_id]
        cases.append(dict(key=[r.case_id], values={
            "Building": r.building_name, "Zone": r.zone_id or "collapsed", "Representation": r.representation,
            "Heat setpoint °C": r.heating_setpoint_C, "Cool setpoint °C": r.cooling_setpoint_C,
            "Capacity J/K": r.capacity_J_K, "Time-constant H W/K": r.H_time_constant_W_K,
            "Solar e0 W": float(f.intercept_W), "Solar e1 W/K": float(f.slope_W_K),
            "Solar fit RMSE W": float(f.RMSE_W)}))
    monthly = [dict(key=[r.case_id, r.period_id], values={h: _plain(getattr(r, f)) for h, f in VB_MONTHLY.items()})
               for r in rows]
    reference = []
    for variant, (utilisation, linear) in VB_VARIANTS.items():
        options = VBOptions(utilisation=utilisation)
        for r in (linear_rows if linear else rows):
            out = calculate_month(r, options)
            reference.append(dict(key=[variant, r.case_id, r.period_id],
                                  values={f: _plain(out[f]) for f in VB_REFERENCE}))
    weather = [dict(key=[row.period_id], values={k: _plain(v) for k, v in row._asdict().items() if k != "period_id"})
               for row in monthly_weather(district.weather).itertuples(index=False)]
    return dict(qss=qss, cases=cases, monthly=monthly, reference=reference, weather=weather)


def simplified(district, config, workdir):
    from dt_prototype.Monthly_SS_simplified.engines.model3 import Model3Engine
    from dt_prototype.Monthly_SS_simplified.engines.semi_stationary import SemiStationaryEngine, SemiStationaryRequest
    from dt_prototype.Monthly_SS_simplified.mapping import write_reference_case_as_model3_inputs
    cases, monthly, tested = [], [], []
    for b in district.buildings:
        bid = str(b.geometry.building_id)
        reference = SemiStationaryEngine().simulate(SemiStationaryRequest(
            run_id="workbook_edition", building_id=bid, scenario_id="baseline", weather_id="workbook",
            building=b, weather=district.weather, config=config, include_zone_results=True))
        labels = [None] + ([str(z.geometry.zone_label) for z in b.zones] if len(b.zones) > 1 else [])
        for label in sorted(labels, key=lambda x: "" if x is None else x):
            name = label or "aggregate"
            mapped = write_reference_case_as_model3_inputs(
                Path(workdir) / bid / name, reference_results=reference, reference_building=b,
                reference_weather=district.weather, run_id="workbook_edition", scenario_id="baseline",
                weather_id="workbook", zone_id=label, config=config, comparison_mode="seasonal_ahu")
            spec = pd.read_csv(mapped.data_dir / "buildings.csv").iloc[0]
            series = pd.read_csv(mapped.data_dir / "timeseries.csv").set_index("period_id")
            case_id = f"{bid}|{name}"
            cases.append(dict(key=[case_id], values={
                "building_id": bid, "building_name": b.name, "zone_id": name,
                "case_scope": "building_aggregate" if label is None else f"individual_zone:{label}",
                "A_f_m2": float(spec.conditioned_floor_area_m2), "V_m3": float(spec.conditioned_volume_m3),
                "H_tr_opaque_W_K": float(spec.H_transmission_opaque_W_K),
                "H_tr_windows_W_K": float(spec.H_transmission_windows_W_K), "H_ground_W_K": float(spec.H_ground_W_K),
                "q_ve_ahu_m3_h": float(spec.mechanical_ventilation_m3_h), "q_direct_m3_h": float(spec.infiltration_m3_h),
                "eta_HR_effective": float(spec.heat_recovery_efficiency), "mass_class": str(spec.mass_class),
                "theta_H_C": float(spec.heating_setpoint_C), "theta_C_C": float(spec.cooling_setpoint_C),
                "cooling_enabled": int(spec.cooling_enabled), "ahu_enabled": int(spec.ahu_enabled),
                "eta_ahu_sensible": float(spec.ahu_sensible_recovery_efficiency),
                "ahu_outdoor_ratio": float(spec.ahu_outdoor_air_ratio),
                "T_supply_H_C": float(spec.ahu_supply_heating_C), "T_supply_C_C": float(spec.ahu_supply_cooling_C)}))
            model3 = {r.period_id: r for r in Model3Engine().simulate(mapped.request).records}
            refs = {r.period_id: r for r in reference.records if r.zone_id == label}
            for period in sorted(refs):
                ref, m3 = refs[period], model3[period]
                monthly.append(dict(key=[case_id, period], values={
                    "building_id": bid, "building_name": b.name, "zone_id": name, "days": int(ref.days),
                    "outdoor_temp_C": float(ref.outdoor_temp_C), "aggregated_solar_gain_kWh": float(ref.solar_gain_kWh),
                    "aggregated_internal_gain_kWh": float(ref.internal_gain_kWh),
                    "heating_operation_fraction": float(series.loc[period, "heating_operation_fraction"]),
                    "cooling_operation_fraction": float(series.loc[period, "cooling_operation_fraction"])}))
                tested.append(dict(key=[case_id, period], values={
                    "building_id": bid, "building_name": b.name, "zone_id": name,
                    "python_zone_heating_kWh": m3.zone_sensible_heating_kWh,
                    "python_ahu_heating_kWh": m3.ahu_sensible_heating_kWh,
                    "python_useful_heating_kWh": m3.useful_heating_kWh,
                    "python_zone_cooling_kWh": m3.zone_sensible_cooling_kWh,
                    "python_ahu_cooling_kWh": m3.ahu_sensible_cooling_kWh,
                    "python_useful_cooling_kWh": m3.useful_cooling_kWh,
                    "reference_zone_heating_kWh": ref.zone_sensible_heating_kWh,
                    "reference_ahu_heating_kWh": ref.ahu_sensible_heating_kWh,
                    "reference_useful_heating_kWh": ref.useful_heating_kWh,
                    "reference_zone_cooling_kWh": ref.zone_sensible_cooling_kWh,
                    "reference_ahu_cooling_kWh": ref.ahu_sensible_cooling_kWh,
                    "reference_useful_cooling_kWh": ref.useful_cooling_kWh,
                    "reference_solar_gain_kWh": ref.solar_gain_kWh,
                    "reference_internal_gain_kWh": ref.internal_gain_kWh,
                    "reference_total_gain_kWh": ref.total_gain_kWh}))
    return dict(cases=cases, monthly=monthly, tested=tested)


def energy(run_dir, book):
    frame = pd.read_csv(Path(run_dir) / "energy_monthly.csv")
    frame["building_id"] = frame["building_id"].astype(str)
    reference, inputs = [], []
    fields = [c for c in frame.columns if c not in ("period_id", "building_id", "building_name", "model",
                                                     "representation", "resolution")]
    for scenario, model_family in SCENARIOS[book].items():
        sel = frame[frame.model.str.startswith(model_family)]
        if book == "MS":
            sel = sel[sel.model == "Monthly_SS"]
        for row in sel.itertuples(index=False):
            reference.append(dict(key=[scenario, row.building_id, row.representation, row.period_id],
                                  values={f: float(getattr(row, f)) for f in fields}))
    first_family = next(iter(SCENARIOS[book].values()))
    sel = frame[frame.model.str.startswith(first_family)]
    if book == "VB":
        sel = sel[sel.model.str.startswith("Monthly_SS_VBDD monthly")]
    if book == "MS":
        sel = sel[sel.model == "Monthly_SS"]
    for row in sel.itertuples(index=False):
        period = pd.Period(row.period_id, freq="M")
        inputs.append(dict(key=[row.building_id, row.representation, row.period_id],
                           values={"Hours": period.days_in_month * 24, **{f: float(getattr(row, f)) for f in ENERGY_INPUT_FIELDS}}))
    return reference, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--energy-run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    project = ProjectInputs.load(args.config)
    district = project.preprocess()
    operating = {k: tuple(v) if k.endswith("_season") else v for k, v in project.configuration["operating"].items()}
    config = SimulationConfig(**operating)
    vb = vbdd_and_qss(district, config)
    with tempfile.TemporaryDirectory() as tmp:
        si = simplified(district, config, tmp)
    weather = {r["key"][0]: r["values"]["outdoor_temp_C"] for r in vb["weather"]}
    out = {"MS:QSS_Inputs": vb["qss"], "VB:In_Cases": vb["cases"], "VB:In_Monthly": vb["monthly"],
           "VB:Python_Reference": vb["reference"], "VB:Weather": vb["weather"],
           "SI:In_Cases": si["cases"], "SI:In_Monthly": si["monthly"], "SI:Tested_Results": si["tested"]}
    for book in ("MS", "SI", "VB"):
        reference, inputs = energy(args.energy_run, book)
        for item in inputs:
            item["values"]["Outdoor °C"] = weather[item["key"][2]]
        out[f"{book}:Energy_Reference"], out[f"{book}:Energy_Inputs"] = reference, inputs
    args.out.write_text(json.dumps(out, default=_plain), encoding="utf-8")
    print({k: len(v) for k, v in out.items()})


if __name__ == "__main__":
    main()
