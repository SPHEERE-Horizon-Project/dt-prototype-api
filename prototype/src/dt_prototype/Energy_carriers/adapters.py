"""Thermal solvers → common positive interval-energy contract.

The shared comparison boundary is sensible zone plus separate sensible AHU,
with ideal thermal emitters. Default runs exclude latent/reheat loads. Explicit
moisture mode adds independent latent services and gross AHU coil corrections.
"""
from dataclasses import dataclass
from pathlib import Path
import numpy as np
import pandas as pd

from dt_prototype.common.output_paths import output_component
from .config import SERVICES
from .engine import calculate, ENERGY_INPUTS, aggregate_inputs

THERMAL = [f"{s}_kWh" for s in SERVICES if s != "dhw"]


@dataclass
class ThermalCase:
    """One solver/representation alternative, not an additive scenario part.

    Zone frames share ordered time/month axes and positive interval kWh for
    THERMAL services. Dynamic adapters integrate W using the actual timestep;
    monthly adapters already return kWh. Collapsed cases cannot recover zone
    meter demands. Keep carrier conversion outside this thermal boundary.
    """
    name: str
    resolution: str
    representation: str
    zones: dict[str, pd.DataFrame]

    def total(self):
        frames = list(self.zones.values())
        base = frames[0][["time", "period_id"]].copy()
        for f in frames[1:]:
            if not f[["time", "period_id"]].equals(base):
                raise ValueError("Zone time axes do not match")
        for field in THERMAL:
            base[field] = sum(f[field].to_numpy() for f in frames)
        for field in ('humidification_kWh','dehumidification_kWh'):
            if field in frames[0]:base[field]=sum(f[field].to_numpy() for f in frames)
        return base


def _frame(index, values):
    index = pd.DatetimeIndex(index)
    result = pd.DataFrame(dict(time=index.astype(str), period_id=index.to_period("M").astype(str), **values))
    if not np.isfinite(result[THERMAL]).all().all() or (result[THERMAL] < -1e-8).any().any():
        raise ValueError("Invalid thermal demand from solver")
    result[THERMAL] = result[THERMAL].clip(lower=0)
    return result


def solve_cases(building, weather, operating, engine, directory: Path, *, dynamic_options=None,
                zone_mode="both", vb_solar="direct", vb_options=None):
    """Return native zone sums and, where supported, a separate collapsed case.

    A new forward family should translate prepared physical inputs and map its
    output here; shared systems must not be reimplemented in the solver. The
    existing monthly abstract engine interface is local to the simplified
    component, not a prerequisite for dynamic adapters.
    """
    operation = {k: tuple(v) if k.endswith("_season") else v for k, v in operating.items()}
    from dt_prototype.common.moisture import options as moisture_options, monthly_component
    wet=moisture_options(operation.get('moisture')).enabled
    multiple = len(building.zones) > 1
    representation = "sum_of_independent_zones" if multiple else "native_single_zone"
    if engine == "Dynamic_RC":
        from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig
        from dt_prototype.Dynamic_RC.simulation.runner import run_building
        options = dict(dynamic_options or {})
        if options.get("plants", False) or (options.get("latent", True) and not wet) or options.get("pv_battery", False):
            raise ValueError("Shared sensible comparison requires dynamic plants=false, latent=false, pv_battery=false; legacy plants alter emitter physics")
        result = run_building(building, weather, SimulationConfig(**operation, **options))
        directory.mkdir(parents=True, exist_ok=True)
        result.to_csv(directory / "thermal_dynamic.csv", index_label="time")
        dt = weather.timestep_seconds / 3.6e6
        zones = {}
        for zi in building.zones:
            label = str(zi.geometry.zone_label)
            prefix = f"zone_{label}_" if multiple else ""
            zones[label] = _frame(result.index, dict(
                zone_heating_kWh=result[prefix + "heating_load"].to_numpy() * dt,
                zone_cooling_kWh=-result[prefix + "cooling_load"].to_numpy() * dt,
                ahu_heating_kWh=result[prefix + "ahu_sensible_load"].clip(lower=0).to_numpy() * dt,
                ahu_cooling_kWh=-result[prefix + "ahu_sensible_load"].clip(upper=0).to_numpy() * dt,
            ))
            if wet:
                f=zones[label]
                f['ahu_heating_kWh']=result[prefix+'ahu_heating_coil_load'].to_numpy()*dt
                f['ahu_cooling_kWh']=-result[prefix+'ahu_cooling_coil_load'].to_numpy()*dt
                f['humidification_kWh']=(result[prefix+'latent_load'].clip(lower=0)+result[prefix+'ahu_latent_load'].clip(lower=0)).to_numpy()*dt
                f['dehumidification_kWh']=-(result[prefix+'latent_load'].clip(upper=0)+result[prefix+'ahu_latent_load'].clip(upper=0)).to_numpy()*dt
        return [ThermalCase("Dynamic_RC " + options.get("model", "7R2C"), "dynamic", representation, zones)]
    from dt_prototype.Monthly_SS.simulation.config import SimulationConfig
    config = SimulationConfig(**operation)
    if engine == "Monthly_SS":
        from dt_prototype.Monthly_SS.run import run_building
        result = run_building(building, weather, config)
        zones = {}
        for zi in building.zones:
            label = str(zi.geometry.zone_label)
            prefix = f"zone_{label}_" if multiple else ""
            zones[label] = _frame(result.index, {field: result[prefix + original].to_numpy() for field, original in zip(
                THERMAL, ["heating_demand_kWh", "ahu_heating_demand_kWh", "cooling_demand_kWh", "ahu_cooling_demand_kWh"])})
        _attach_moisture(zones,building,weather,config)
        return [ThermalCase("Monthly_SS", "monthly", representation, zones)]
    if engine == "Monthly_SS_simplified":
        from dt_prototype.Monthly_SS_simplified.mapping.prepared_inputs import prepare_mapping_inputs
        from dt_prototype.Monthly_SS_simplified.mapping import write_reference_case_as_model3_inputs
        from dt_prototype.Monthly_SS_simplified.engines.model3 import Model3Engine
        prepared = prepare_mapping_inputs(building, weather, config)
        labels = [str(z.geometry.zone_label) for z in building.zones] if multiple else [None]
        if multiple and zone_mode == "collapsed":
            labels = [None]
        elif multiple and zone_mode == "both":
            labels += [None]
        zones, collapsed = {}, None
        for label in labels:
            mapped = write_reference_case_as_model3_inputs(directory / "mapped" / output_component(label or "collapsed"),
                reference_results=prepared, reference_building=building, reference_weather=weather,
                run_id=directory.name, scenario_id="shared_energy", weather_id="shared_epw",
                zone_id=label, comparison_mode="seasonal_ahu", config=config)
            result = Model3Engine().simulate(mapped.request).to_frame().sort_values("period_id")
            frame = _frame(pd.to_datetime(result.period_id + "-01"), {field: result[original].to_numpy() for field, original in zip(
                THERMAL, ["zone_sensible_heating_kWh", "ahu_sensible_heating_kWh", "zone_sensible_cooling_kWh", "ahu_sensible_cooling_kWh"])})
            if label is None and multiple:
                collapsed = ThermalCase("Monthly_SS_simplified collapsed", "monthly", "single_zone_collapsed", {"collapsed": frame})
            else:
                zones[label or str(building.zones[0].geometry.zone_label)] = frame
        cases = [ThermalCase("Monthly_SS_simplified zone sum", "monthly", representation, zones)] if zones else []
        _attach_moisture(zones,building,weather,config)
        if collapsed:_attach_moisture(collapsed.zones,building,weather,config)
        return cases + ([collapsed] if collapsed else [])
    if engine == "Monthly_SS_VBDD":
        from dt_prototype.Monthly_SS_VBDD import simulate, VBOptions
        from dt_prototype.Monthly_SS_VBDD.preprocessing import prepare_building
        from dt_prototype.Monthly_SS_VBDD.weather import temperature_linear_solar
        rows = prepare_building(building, weather, config)
        if vb_solar == "temperature_linear":
            rows, fit = temperature_linear_solar(rows)
            directory.mkdir(parents=True, exist_ok=True)
            fit.to_csv(directory / "vb_solar_fit.csv", index=False)
        options = vb_options or VBOptions()
        result = simulate(rows, options)
        variant = ("Monthly_SS_VBDD fixed linear" if vb_solar == "temperature_linear" else "Monthly_SS_VBDD fixed") if options.utilisation == "fixed" else ("Monthly_SS_VBDD linear" if vb_solar == "temperature_linear" else "Monthly_SS_VBDD monthly")
        zones, collapsed = {}, None
        for case, g in result.groupby("case_id", sort=True):
            g = g.sort_values("period_id")
            frame = _frame(pd.to_datetime(g.period_id + "-01"), {field: g[field].to_numpy() for field in THERMAL})
            if str(g.iloc[0].representation).startswith("single_zone_collapsed"):
                collapsed = ThermalCase(variant + " collapsed", "monthly", "single_zone_collapsed", {"collapsed": frame})
            else:
                zones[str(g.iloc[0].zone_id)] = frame
        cases = [] if multiple and zone_mode == "collapsed" else [ThermalCase(variant + " zone sum", "monthly", representation, zones)]
        if collapsed and zone_mode in ("collapsed", "both"):
            cases.append(collapsed)
        for case in cases:_attach_moisture(case.zones,building,weather,config)
        return cases
    raise ValueError(f"Unknown thermal engine {engine}")


def energy_inputs(case, common):
    frame = common.intervals.copy() if case.resolution == "dynamic" else common.monthly()
    thermal = case.total()
    # Compare parsed time axes, since midnight string formatting can differ.
    if not np.array_equal(pd.to_datetime(frame.time), pd.to_datetime(thermal.time)):
        raise ValueError("Thermal and common input times differ")
    if not np.array_equal(frame.period_id, thermal.period_id):
        raise ValueError("Thermal and common input months differ")
    frame[THERMAL] = thermal[THERMAL].to_numpy()
    for col in ('humidification_kWh','dehumidification_kWh'):
        if col in thermal:frame[col]=thermal[col].to_numpy()
    return frame


def _attach_moisture(zones,building,weather,config):
    """Additional water balance is summed by physical zones, never collapsed.

    Even a collapsed sensible approximation retains the actual airflow and
    humidity bands of its constituent spaces for moisture demand.
    """
    from dt_prototype.common.moisture import options,monthly_component
    if not options(config.moisture).enabled:return
    parts={z.geometry.zone_label:monthly_component(building,weather,config,i)
           for i,z in enumerate(building.zones)}
    for label,frame in zones.items():
        selected=list(parts.values()) if label=='collapsed' else [parts[label]]
        frame['humidification_kWh']=sum((p.zone_humidification_kWh+p.ahu_humidification_kWh).to_numpy() for p in selected)
        frame['dehumidification_kWh']=sum((p.zone_dehumidification_kWh+p.ahu_dehumidification_kWh).to_numpy() for p in selected)
        frame['ahu_heating_kWh']+=sum(p.ahu_reheat_adjustment_kWh.to_numpy() for p in selected)
        frame['ahu_cooling_kWh']+=sum(p.ahu_cooling_adjustment_kWh.to_numpy() for p in selected)


def zone_allocations(case, common, result):
    """Allocate converted service energy to original zones by their useful demand.

    This reports the common building systems, not independent zone meters.
    Collapsed calculations have no reconstructable individual zone demands.
    """
    allocations = []
    for label, thermal in case.zones.items():
        if label == "collapsed":
            supplemental = common.intervals if case.resolution == "dynamic" else common.monthly()
        else:
            supplemental = common.zones[label]
            if case.resolution == "monthly":
                supplemental = aggregate_inputs(supplemental)
        for service in list(SERVICES)+[s for s in ('humidification','dehumidification') if f'{s}_kWh' in thermal]:
            demand = supplemental.dhw_kWh.to_numpy() if service == "dhw" else thermal[f"{service}_kWh"].to_numpy()
            total = result.services[result.services.service == service].reset_index(drop=True)
            ratio = np.divide(demand, total.useful_demand_kWh.to_numpy(), out=np.zeros(len(demand)), where=total.useful_demand_kWh.to_numpy() > 0)
            row = total[["period_id", "service", "technology", "carrier"]].copy()
            row["zone_id"] = label
            row["useful_demand_kWh"] = demand
            for field in ("delivered_kWh", "auxiliary_kWh", "solar_thermal_used_kWh", "generator_output_kWh"):
                row[field] = total[field].to_numpy() * ratio
            allocations.append(row)
    fields = ["useful_demand_kWh", "delivered_kWh", "auxiliary_kWh", "solar_thermal_used_kWh", "generator_output_kWh"]
    return pd.concat(allocations).groupby(["period_id", "zone_id", "service", "technology", "carrier"], as_index=False)[fields].sum()
