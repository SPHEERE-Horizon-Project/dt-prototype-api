"""B1: measured periods, monthly balance rows and the attribution of metered series to the balance paths.

Nothing here re-implements the physics. For a parameter set and a measured period:

- ``prepare_period`` makes a ``dt-prepare`` snapshot with the period's weather and
  calls ``Monthly_SS_VBDD.preprocessing.prepare_building`` and
  ``Monthly_SS_VBDD.model.simulate`` unchanged (individual zones of the metered
  building). Their monthly zone and AHU heating and cooling equal the Monthly_SS
  forward results (same algebra, including the AHU coil of
  ``_ahu_sensible_balance``).
- ``attribution`` maps every metered series onto the four balance paths
  (zone heating, AHU heating, zone cooling, AHU cooling):
  ``E_m = sum_p a_p,m * Q_p,m + b_m``. The coefficients follow the
  Energy_carriers equations at monthly resolution (delivered = useful /
  (chain x performance at the month's outdoor temperature); auxiliary =
  generated x rate), read from one forward run as delivered/useful ratios;
  ``b`` is the remainder (DHW, appliances, fans, base load, solar-thermal
  netting), independent of the calibrated parameters. A second run with
  perturbed parameters must be reproduced exactly (``verify_attribution``);
  otherwise the series is refused (for example grid import netted against PV,
  whose netting is not linear).

Sub-meters (an AHU heat meter, a zone heat meter, a second carrier) use the same
attribution on their own column, so they add equations to the same estimate.
"""
from __future__ import annotations

import copy
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

PATHS = ("zone_heating", "ahu_heating", "zone_cooling", "ahu_cooling")
HEATING_PATHS = ("zone_heating", "ahu_heating")
# Identifiable groups of one heating meter (docs/calibration.md, bridge method). Without priors at most one
# parameter per group can be estimated: H/eta and the balance point (set point against gains) are not
# separable from one meter, and AHU flow against heat recovery only weakly.
GROUPS = {"infiltration_ach": "H", "opaque_u_scale": "H", "window_u_scale": "H",
          "heating_setpoint_C": "balance", "electric_gains_scale": "balance",
          "dhw_scale": "base", "heating_generation_scale": "meter",
          "ventilation_flow_scale": "ventilation", "ahu_heat_recovery_eff": "ventilation"}
SUPPORTED = {"infiltration_ach", "heating_setpoint_C", "opaque_u_scale", "window_u_scale", "electric_gains_scale",
             "ventilation_flow_scale", "ahu_heat_recovery_eff", "dhw_scale", "heating_generation_scale"}
LATER: dict[str, str] = {}
# dhw_scale acts on the DHW term (useful DHW x value / start) and heating_generation_scale on the delivered
# part of the heating coefficients (x start / value); both enter predict() as factors.
FACTOR_PARAMETERS = {"dhw_scale": "dhw", "heating_generation_scale": "generation"}
# Perturbation of the verification run (moves zone heating, AHU heating, cooling, DHW and the generation). A
# parameter whose effect reaches the remainder b of a series (electric gains on an electricity meter,
# ventilation flow on the fans) makes the verification fail for that series, which is then refused.
VERIFY_STEP = {"infiltration_ach": 0.1, "heating_setpoint_C": 1.0, "opaque_u_scale": 0.1, "window_u_scale": 0.1,
               "electric_gains_scale": 0.1, "ventilation_flow_scale": 0.1, "ahu_heat_recovery_eff": 0.05,
               "dhw_scale": 0.1, "heating_generation_scale": 0.05}
ATTRIBUTION_ENGINE = "Monthly_SS"
ELECTRIC_COLUMNS = ("gross_electricity_kWh", "imported_electricity_kWh", "grid_import_kWh")
DHW_COLUMNS = ("dhw_kWh", "dhw_delivered_kWh")
BASE_ONLY_COLUMNS = ("appliances_kWh",)
PERIOD_KEYS = {"year", "weather"}
WEATHER_KEYS = {"epw", "monthly_mean_csv"}


# --------------------------------------------------------------------------------------------- #
# Parameters
# --------------------------------------------------------------------------------------------- #
def check_parameters(parameters: list[dict]) -> dict:
    """Refuse parameters the bridge cannot use; several parameters per group only if each has a prior."""
    groups: dict[str, list[dict]] = {}
    for item in parameters:
        name = item["name"]
        if name not in GROUPS:
            raise ValueError(f"parameter {name!r} acts on several balance groups at once and is not supported by "
                             f"the bridge method; supported: {sorted(SUPPORTED)}")
        if name not in SUPPORTED:
            raise ValueError(f"parameter {name!r} needs {LATER[name]} before the bridge method can use it")
        groups.setdefault(GROUPS[name], []).append(item)
    for group, items in groups.items():
        if len(items) > 1 and any(item.get("prior") is None for item in items):
            names = [item["name"] for item in items]
            raise ValueError(f"parameters {names} are all in the {group!r} group; one meter cannot separate them "
                             f"(only their combined effect is identifiable). Calibrate one and fix the others "
                             f"from evidence, or give each of them a prior")
    return {item["name"]: GROUPS[item["name"]] for item in parameters}


def data_only_parameters(parameters: list[dict]) -> list[dict]:
    """The first parameter listed in each group: the estimate without priors that is always reported."""
    seen, out = set(), []
    for item in parameters:
        group = GROUPS[item["name"]]
        if group not in seen:
            seen.add(group)
            out.append({k: v for k, v in item.items() if k != "prior"})
    return out


# --------------------------------------------------------------------------------------------- #
# Periods and weather
# --------------------------------------------------------------------------------------------- #
def validate_periods(items, base: Path) -> list[dict]:
    """Check the ``periods`` list of a bridge calibration (no file is written)."""
    from dt_prototype.common.input_validation import validate_calendar
    if not isinstance(items, list) or not items:
        raise ValueError("periods must be a non-empty list")
    out, years = [], set()
    for index, item in enumerate(items):
        label = f"periods[{index}]"
        if not isinstance(item, dict) or set(item) != PERIOD_KEYS:
            raise ValueError(f"{label}: needs exactly {sorted(PERIOD_KEYS)}")
        year = item["year"]
        try:
            validate_calendar(year)
        except ValueError as error:
            raise ValueError(f"{label}.year: {error}") from None
        if year in years:
            raise ValueError(f"{label}: duplicate year {year}")
        years.add(year)
        weather = item["weather"]
        if not isinstance(weather, dict) or len(weather) != 1 or not set(weather) <= WEATHER_KEYS:
            raise ValueError(f"{label}.weather needs exactly one of {sorted(WEATHER_KEYS)}")
        kind, value = next(iter(weather.items()))
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label}.weather.{kind} must be a file path")
        source = (base / value).resolve()
        if not source.is_file():
            raise ValueError(f"{label}.weather.{kind}: file not found: {source}")
        if kind == "monthly_mean_csv":
            read_monthly_means(source, year)
        out.append(dict(year=int(year), kind="epw" if kind == "epw" else "monthly_mean", source=source))
    return sorted(out, key=lambda p: p["year"])


def read_monthly_means(path: Path, year: int) -> dict[int, float]:
    """``period,temperature_C`` with YYYY-MM months of ``year``; returns {month: mean temperature}."""
    frame = pd.read_csv(path, dtype={"period": str})
    if list(frame.columns) != ["period", "temperature_C"]:
        raise ValueError(f"{path.name}: columns must be period,temperature_C")
    means = {}
    for row in frame.itertuples():
        period = str(row.period)
        if len(period) != 7 or period[4] != "-" or period[:4] != str(year):
            raise ValueError(f"{path.name}: period {period!r} is not a YYYY-MM month of {year}")
        month = int(period[5:])
        if not 1 <= month <= 12 or month in means:
            raise ValueError(f"{path.name}: invalid or duplicate month {period}")
        value = float(row.temperature_C)
        if not math.isfinite(value) or not -60 <= value <= 60:
            raise ValueError(f"{path.name}: temperature of {period} must be finite between -60 and 60 C")
        means[month] = value
    if not means:
        raise ValueError(f"{path.name}: no months")
    return means


def shifted_reference_epw(reference_epw: Path, year: int, means: dict[int, float], output: Path) -> dict:
    """Reference EPW with each measured month's dry bulb and dew point shifted to the measured mean.

    Solar, wind and humidity fields are the reference year's. Months without a measured mean are left
    unshifted and listed. The year field is relabelled. This is an approximation for monthly engines
    and is flagged in every output.
    """
    text = Path(reference_epw).read_text(encoding="latin-1")
    lines = text.splitlines(keepends=True)
    header, data = lines[:8], lines[8:]
    if len(data) != 8760:
        raise ValueError(f"{reference_epw}: expected 8760 data rows")
    fields = [line.rstrip("\r\n").split(",") for line in data]
    endings = [line[len(line.rstrip("\r\n")):] for line in data]
    months = np.array([int(f[1]) for f in fields])
    dry = np.array([float(f[6]) for f in fields])
    reference = {m: float(dry[months == m].mean()) for m in range(1, 13)}
    shifts = {m: (means[m] - reference[m]) if m in means else 0.0 for m in range(1, 13)}
    out = []
    for f, ending in zip(fields, endings):
        m = int(f[1])
        f = list(f)
        f[0] = str(year)
        if shifts[m]:
            f[6] = f"{float(f[6]) + shifts[m]:.4f}"
            f[7] = f"{float(f[7]) + shifts[m]:.4f}"
        out.append(",".join(f) + ending)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(header) + "".join(out), encoding="latin-1", newline="")
    return dict(reference_epw=str(reference_epw), year=year, epw=str(output),
                months={f"{year}-{m:02d}": dict(reference_mean_C=round(reference[m], 6),
                                                measured_mean_C=means.get(m), shift_K=round(shifts[m], 6),
                                                measured=m in means) for m in range(1, 13)},
                approximation="dry bulb and dew point shifted per month to the measured mean; solar, wind and "
                              "humidity from the reference year")


@dataclass(frozen=True)
class Period:
    year: int
    kind: str
    source: Path
    epw: Path
    report: dict

    @property
    def months(self) -> list[str]:
        return [f"{self.year}-{m:02d}" for m in range(1, 13)]


def materialise_periods(periods: list[dict], reference_epw: Path, folder: Path) -> list[Period]:
    out = []
    for item in periods:
        if item["kind"] == "epw":
            out.append(Period(item["year"], "epw", item["source"], item["source"], {}))
        else:
            means = read_monthly_means(item["source"], item["year"])
            epw = folder / f"weather_{item['year']}_shifted.epw"
            report = shifted_reference_epw(reference_epw, item["year"], means, epw)
            (folder / f"weather_{item['year']}_shift.json").write_text(json.dumps(report, indent=2) + "\n",
                                                                       encoding="utf-8", newline="\n")
            out.append(Period(item["year"], "monthly_mean", item["source"], epw, report))
    return out


# --------------------------------------------------------------------------------------------- #
# Prepared balance rows
# --------------------------------------------------------------------------------------------- #
@dataclass
class Prepared:
    values: dict
    year: int
    rows: pd.DataFrame          # VBDD result per zone and month (individual zones)
    monthly: pd.DataFrame       # per month: paths, temperature, days, partial-operation flags
    floor_area_m2: float
    zones: int


class Workspace:
    """Preparation cache of one calibration (inside its output folder; nothing is shared between runs)."""

    def __init__(self, setup: dict, building_id: str, folder: Path):
        self.setup, self.building_id, self.folder = setup, str(building_id), Path(folder)
        self._memory: dict = {}
        self.preparations = 0

    def _key(self, values: dict, period: Period) -> str:
        text = json.dumps(dict(values={k: round(float(v), 9) for k, v in sorted(values.items())},
                               year=period.year, epw=str(period.epw)), sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def prepare(self, values: dict, period: Period) -> Prepared:
        key = self._key(values, period)
        if key in self._memory:
            return self._memory[key]
        result = prepare_period(self.setup, values, period, self.building_id, self.folder / key)
        self.preparations += 1
        self._memory[key] = result
        return result


def prepare_period(setup: dict, values: dict, period: Period, building_id: str, folder: Path) -> Prepared:
    from dt_prototype.common.project import ProjectInputs
    from dt_prototype.Monthly_SS.simulation.config import SimulationConfig
    from dt_prototype.Monthly_SS_VBDD.model import simulate
    from dt_prototype.Monthly_SS_VBDD.preprocessing import prepare_building
    from dt_prototype.preparation import prepare_setup
    inputs = folder / "inputs"
    log = io.StringIO()
    with redirect_stdout(log), redirect_stderr(log):
        if not (inputs / "project.json").is_file():
            overrides = dict(values, weather_epw=str(period.epw), calendar_year=period.year)
            prepare_setup(copy.deepcopy(setup), inputs, overrides)
        project = ProjectInputs.load(inputs / "project.json")
        district = project.preprocess()
    config = SimulationConfig(**{k: tuple(v) if k.endswith("_season") else v
                                 for k, v in project.configuration["operating"].items()})
    buildings = [b for b in district.buildings if str(b.geometry.building_id) == str(building_id)]
    if not buildings:
        raise ValueError(f"the metered building {building_id!r} is not in the setup")
    building = buildings[0]
    rows = simulate(prepare_building(building, district.weather, config, include_collapsed=False))
    return Prepared(values=dict(values), year=period.year, rows=rows, monthly=monthly_paths(rows),
                    floor_area_m2=float(sum(z.geometry.net_floor_area for z in building.zones)),
                    zones=int(rows.zone_id.nunique()))


def monthly_paths(rows: pd.DataFrame) -> pd.DataFrame:
    """Sum the zones per month; flag months of partial heating or cooling operation."""
    frame = rows.copy()
    for mode in ("heating", "cooling"):
        column = f"H_{mode}_W_K"
        full = frame.groupby("zone_id")[column].transform("max")
        frame[f"partial_{mode}"] = (frame[column] > 0) & (frame[column] < 0.99 * full)
    grouped = frame.groupby("period_id", sort=True)
    out = pd.DataFrame(dict(
        days=grouped.days.first(), outdoor_temp_C=grouped.outdoor_temp_C.first(),
        zone_heating=grouped.zone_heating_kWh.sum(), ahu_heating=grouped.ahu_heating_kWh.sum(),
        zone_cooling=grouped.zone_cooling_kWh.sum(), ahu_cooling=grouped.ahu_cooling_kWh.sum(),
        heating_enabled=grouped.heating_enabled.max(), cooling_enabled=grouped.cooling_enabled.max(),
        partial_heating=grouped.partial_heating.max(), partial_cooling=grouped.partial_cooling.max()))
    return out.reset_index()


def lumped(prepared: Prepared) -> dict:
    """Lumped balance quantities of one prepared period (for interpretation, not estimated directly)."""
    rows = prepared.rows
    heating = rows[rows.heating_enabled & (rows.zone_heating_kWh > 0)]
    h_full = float(rows.groupby("zone_id").H_heating_W_K.max().sum())
    weights = heating.heating_degree_days_K_day * heating.H_heating_W_K
    balance = float((heating.balance_heating_C * weights).sum() / weights.sum()) if weights.sum() > 0 else None
    gains = float((heating.eta_heating * heating.gains_W).groupby(heating.period_id).sum().mean()) if len(heating) else None
    return dict(year=prepared.year, H_heating_full_W_K=h_full,
                balance_temperature_C=balance,
                useful_gains_heating_months_W=gains,
                useful_gains_W_m2=None if gains is None else gains / prepared.floor_area_m2,
                annual_zone_heating_kWh=float(prepared.monthly.zone_heating.sum()),
                annual_ahu_heating_kWh=float(prepared.monthly.ahu_heating.sum()),
                annual_zone_cooling_kWh=float(prepared.monthly.zone_cooling.sum()),
                annual_ahu_cooling_kWh=float(prepared.monthly.ahu_cooling.sum()),
                floor_area_m2=prepared.floor_area_m2, zones=prepared.zones)


# --------------------------------------------------------------------------------------------- #
# Forward energy runs and attribution
# --------------------------------------------------------------------------------------------- #
def energy_run(setup: dict, overrides: dict, folder: Path, engine: str, model, diagnostics: str = "core") -> Path:
    """One ``dt-prepare`` snapshot and its forward energy run (the same call as dt-calibrate's candidates)."""
    from dt_prototype.Energy_carriers.workflow import run_project
    from dt_prototype.Monthly_SS_VBDD import VBOptions
    from dt_prototype.common.json_io import load_json
    from dt_prototype.preparation import prepare_setup
    log = io.StringIO()
    with redirect_stdout(log), redirect_stderr(log):
        inputs = prepare_setup(copy.deepcopy(setup), folder / "inputs", overrides)
        run_project(inputs / "project.json", inputs / "energy.json", folder / "energy", engine=engine, model=model,
                    zone_mode="sum", vb_solar="direct", vb_options=VBOptions(), diagnostics=diagnostics,
                    progress=lambda *a, **k: None)
    manifest = load_json(folder / "energy" / "manifest.json")
    if manifest.get("status") != "complete":
        raise RuntimeError(f"forward run {folder.name} ended with status {manifest.get('status')!r}")
    return folder / "energy"


def representation_for(zones: int) -> str:
    return "native_single_zone" if zones == 1 else "sum_of_independent_zones"


def run_rows(run: Path, building_id: str, model: str, representation: str) -> pd.DataFrame:
    monthly = pd.read_csv(run / "energy_monthly.csv", dtype={"building_id": str, "period_id": str})
    rows = monthly[(monthly.building_id == str(building_id)) & (monthly.model == model)
                   & (monthly.representation == representation)].sort_values("period_id")
    if len(rows) != 12:
        raise ValueError(f"energy run {run}: expected 12 months for building {building_id}, model {model}, "
                         f"representation {representation}")
    return rows.reset_index(drop=True)


def _technology(energy_config: dict, building_id: str, path: str) -> dict:
    building = energy_config["buildings"][str(building_id)]
    return energy_config["technologies"][building["services"][path]]


def _dhw_slopes(rows: pd.DataFrame, energy_config: dict, building_id: str, temperatures: np.ndarray) -> dict:
    """Generated, delivered and auxiliary energy per kWh of useful DHW, month by month.

    Energy_carriers at monthly resolution: required = useful/chain, solar = min(required, available) x
    utilisation, generated = required - solar. When the collector is the limit (required >= available) a
    further kWh of DHW is all generated (slope 1/chain); when demand is the limit the collector covers the
    share ``utilisation`` (slope (1 - utilisation)/chain). The verification run checks the regime.
    """
    from dt_prototype.Energy_carriers.config import PerformanceCurve, monthly_values
    tech = _technology(energy_config, building_id, "dhw")
    chain = float(np.prod([tech[k] for k in ("distribution_efficiency", "emission_efficiency",
                                              "regulation_efficiency")]))
    perf, _ = PerformanceCurve.from_dict(tech["performance"]).evaluate(temperatures)
    building = energy_config["buildings"][str(building_id)]
    months = pd.to_datetime(rows.period_id + "-01").dt.month.to_numpy() - 1
    utilisation = monthly_values(building["solar_thermal"]["monthly_utilisation"], "ST factor")[months]
    required = rows["dhw_kWh"].to_numpy(dtype=float) / chain
    available = rows["solar_thermal_available_kWh"].to_numpy(dtype=float)
    generated = np.where(required < available, (1.0 - utilisation) / chain, 1.0 / chain)
    return dict(carrier=tech["carrier"], delivered=generated / perf,
                auxiliary=generated * float(tech["auxiliary_kWh_per_kWh_generated"]))


def attribution(run: Path, building_id: str, representation: str, columns: dict[str, str],
                temperatures: pd.Series, model: str = ATTRIBUTION_ENGINE) -> pd.DataFrame:
    """Coefficients of every series column, from one Monthly_SS run.

    ``E = sum_p a_p Q_p + a_dhw Q_dhw + b``. For the heating paths ``d_p`` is the part of ``a_p`` that is
    delivered energy (divided by the generation efficiency; the auxiliary part is not), so that a
    generation scale can act on it. ``q_dhw`` is the run's useful DHW. ``temperatures`` (index period_id)
    are the monthly outdoor temperatures used where a path is zero in the run (the coefficient then comes
    from the technology's chain and performance curve, as Energy_carriers computes it). ``model`` is the
    run's model label (Monthly_SS by default; B6 reads the reference run of the calibrated engine).
    """
    from dt_prototype.Energy_carriers.config import PerformanceCurve
    from dt_prototype.common.json_io import load_json
    rows = run_rows(run, building_id, model, representation)
    energy_config = load_json(run / "energy_config_resolved.json")
    month_temperatures = temperatures.reindex(rows.period_id).to_numpy(dtype=float)
    ratios = {}
    for path in PATHS:
        tech = _technology(energy_config, building_id, path)
        chain = float(np.prod([tech[k] for k in ("distribution_efficiency", "emission_efficiency",
                                                  "regulation_efficiency")]))
        perf, _ = PerformanceCurve.from_dict(tech["performance"]).evaluate(month_temperatures)
        useful = rows[f"{path}_kWh"].to_numpy(dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            delivered = np.where(useful > 0, rows[f"{path}_delivered_kWh"].to_numpy(dtype=float) / useful,
                                 1.0 / (chain * perf))
            aux = np.where(useful > 0, rows[f"{path}_auxiliary_kWh"].to_numpy(dtype=float) / useful,
                           float(tech["auxiliary_kWh_per_kWh_generated"]) / chain)
        ratios[path] = dict(carrier=tech["carrier"], delivered=delivered, auxiliary=aux)
    dhw = _dhw_slopes(rows, energy_config, building_id, month_temperatures)
    carriers = sorted({c for c in energy_config.get("carriers", {})})
    frames = []
    for sid, column in columns.items():
        if column not in rows:
            raise ValueError(f"series {sid}: column {column!r} is not in energy_monthly.csv")
        coefficients = {path: np.zeros(12) for path in PATHS}
        delivered_part = {path: np.zeros(12) for path in HEATING_PATHS}
        a_dhw = np.zeros(12)
        if column in {f"{p}_kWh" for p in PATHS}:
            coefficients[column[:-4]] = np.ones(12)
        elif column in {f"{p}_delivered_kWh" for p in PATHS}:
            path = column[:-len("_delivered_kWh")]
            coefficients[path] = ratios[path]["delivered"]
            if path in HEATING_PATHS:
                delivered_part[path] = ratios[path]["delivered"]
        elif column == "dhw_kWh":
            a_dhw = np.ones(12)
        elif column == "dhw_delivered_kWh":
            a_dhw = dhw["delivered"]
        elif column in ELECTRIC_COLUMNS:
            electric = lambda r: r["carrier"] == "electricity"  # noqa: E731
            for path in PATHS:
                coefficients[path] = ratios[path]["delivered"] * electric(ratios[path]) + ratios[path]["auxiliary"]
                if path in HEATING_PATHS:
                    delivered_part[path] = ratios[path]["delivered"] * electric(ratios[path])
            a_dhw = dhw["delivered"] * electric(dhw) + dhw["auxiliary"]
        elif any(column in (f"gross_{c}_kWh", f"imported_{c}_kWh") for c in carriers if c != "electricity"):
            carrier = column.split("_", 1)[1][:-4]
            for path in PATHS:
                coefficients[path] = ratios[path]["delivered"] * (ratios[path]["carrier"] == carrier)
                if path in HEATING_PATHS:
                    delivered_part[path] = coefficients[path]
            a_dhw = dhw["delivered"] * (dhw["carrier"] == carrier)
        elif column in BASE_ONLY_COLUMNS:
            pass
        else:
            raise ValueError(f"series {sid}: column {column!r} cannot be attributed to the balance paths")
        energy = rows[column].to_numpy(dtype=float)
        q_dhw = rows["dhw_kWh"].to_numpy(dtype=float)
        explained = sum(coefficients[p] * rows[f"{p}_kWh"].to_numpy(dtype=float) for p in PATHS) + a_dhw * q_dhw
        frame = pd.DataFrame(dict(series_id=sid, column=column, period_id=rows.period_id.to_numpy(),
                                  **{f"a_{p}": coefficients[p] for p in PATHS},
                                  **{f"d_{p}": delivered_part[p] for p in HEATING_PATHS},
                                  a_dhw=a_dhw, q_dhw=q_dhw, b=energy - explained))
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def predict(attribution_table: pd.DataFrame, monthly: pd.DataFrame, scale: dict | None = None,
            factors: dict | None = None) -> pd.DataFrame:
    """Predicted series energy per month.

    ``E = b + sum_p a_p Q_p + (g - 1) sum_heating d_p Q_p + a_dhw q_dhw f`` with ``factors`` g (generation:
    start / value of ``heating_generation_scale``) and f (DHW: value / start of ``dhw_scale``). ``scale``
    multiplies the heating-path terms per series (meter-efficiency Type B).
    """
    paths = monthly.set_index("period_id")
    g = (factors or {}).get("generation", 1.0)
    f = (factors or {}).get("dhw", 1.0)
    out = []
    for sid, part in attribution_table.groupby("series_id", sort=False):
        part = part.set_index("period_id")
        factor = (scale or {}).get(sid, 1.0)
        value = part.b.copy() + f * part.a_dhw * part.q_dhw
        for p in PATHS:
            coefficient = part[f"a_{p}"]
            if p in HEATING_PATHS:
                coefficient = factor * (coefficient + (g - 1.0) * part[f"d_{p}"])
            value = value + coefficient * paths[p].reindex(part.index)
        out.append(pd.DataFrame(dict(series_id=sid, period_id=part.index, predicted_kWh=value.to_numpy())))
    return pd.concat(out, ignore_index=True)


def verify_attribution(attribution_table: pd.DataFrame, run: Path, building_id: str, representation: str,
                       tolerance: float = 1e-6, factors: dict | None = None) -> dict:
    """The attribution must reproduce a second run with perturbed parameters (exact linear mapping)."""
    rows = run_rows(run, building_id, ATTRIBUTION_ENGINE, representation)
    monthly = pd.DataFrame(dict(period_id=rows.period_id, **{p: rows[f"{p}_kWh"] for p in PATHS}))
    predicted = predict(attribution_table, monthly, factors=factors)
    report = {}
    for sid, part in predicted.groupby("series_id", sort=False):
        column = attribution_table[attribution_table.series_id == sid].column.iloc[0]
        actual = rows.set_index("period_id")[column].reindex(part.period_id).to_numpy(dtype=float)
        deviation = np.abs(part.predicted_kWh.to_numpy() - actual) / np.maximum(np.abs(actual), 1.0)
        worst = int(np.argmax(deviation))
        report[sid] = dict(column=column, max_relative_deviation=float(deviation.max()),
                           worst_month=str(part.period_id.iloc[worst]))
        if deviation.max() > tolerance:
            raise ValueError(f"series {sid} ({column}) is not a linear function of the balance paths: the "
                             f"attribution misses the verification run by {deviation.max():.3g} (relative) in "
                             f"{part.period_id.iloc[worst]}. Typical causes: grid import netted against PV "
                             f"(use electricity_gross_consumption), a load-dependent technology curve, a "
                             f"solar-thermal regime change, or a calibrated parameter that also moves the "
                             f"remainder of this series (electric gains or fans on an electricity meter)")
    return report


def identity_check(prepared: Prepared, run: Path, building_id: str, model: str, representation: str) -> float:
    """Largest relative monthly difference between the bridge paths and a forward run's paths."""
    rows = run_rows(run, building_id, model, representation)
    paths = prepared.monthly.set_index("period_id")
    worst = 0.0
    for p in PATHS:
        a = paths[p].reindex(rows.period_id).to_numpy(dtype=float)
        b = rows[f"{p}_kWh"].to_numpy(dtype=float)
        worst = max(worst, float(np.max(np.abs(a - b) / np.maximum(np.abs(b), 1.0))))
    return worst
