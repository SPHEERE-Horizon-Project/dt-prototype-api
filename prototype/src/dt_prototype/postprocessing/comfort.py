"""Comfort KPIs (IEQ1, IEQ2, IEQ4, IEQ7; R1 and R2 with ``overheating.py``) from simulated and measured series.

Two streams supply per-zone hourly series:

- ``thermal.dynamic``: ``thermal_dynamic.csv`` of a Dynamic_RC energy run,
  located through ``output_component`` exactly as the energy workflow names
  the case folders. Per zone: air, mean radiant and operative temperature and
  relative humidity (a fraction in the export, converted to %). A one-zone
  building has only the building columns, which are then the zone's.
- ``sensor``: a registry ``sensors.csv`` (``series_id, building_id, zone_id,
  quantity, unit, timezone, file``) and one file per series with
  ``time, value, quality``. Time stamps without an offset are local times of
  the registry time zone; local times that do not exist or repeat at a
  daylight-saving change are refused (give offsets, or a fixed-offset zone
  such as ``Etc/GMT-1``, which is also the standard time of the simulation).
  Values whose quality is not ``ok`` are dropped.
  Values are averaged within each clock hour. Missing hours are not filled:
  they lower ``coverage``. Without a mean radiant temperature series the
  radiant temperature is taken equal to the air temperature, and the rows say
  ``tr_assumed_equal_ta``.

Occupied hours come from the comfort settings (weekday and weekend hour
ranges, local time). The clothing value is the heating-season one on the days
of ``comfort.heating_season`` and the cooling-season one otherwise. The
settings air speed is used as the relative air speed of ISO 7730, without a
correction for body movement, and clothing is not adjusted for activity.

Rule ``exceedance`` (params ``band_setting`` and ``output``):

- ``hours_outside`` / ``hours_above``: occupied hours outside the band, or
  above the threshold, in h/yr (IEQ1, IEQ4);
- ``percent_outside`` / ``percent_inside``: share of evaluated occupied
  hours, % (IEQ2 outside EN 16798-1 category II; IEQ7 inside the contracted band).

Hours are counted per year on the evaluated occupied hours; ``coverage`` is
evaluated occupied hours / occupied hours of the year. PMV hours outside the
ISO 7730 validity ranges are not evaluated. Zone rows are written; the
building value is the mean of its zones weighted by zone net area, and the
portfolio value the mean of buildings weighted by building area.

Rows with ``params.free_running`` (R1, R2) use only free-running runs; the TM52
outputs (``overheating.TM52_OUTPUTS``) take the worst zone as the building value
and the worst building as the portfolio value.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from dt_prototype.common.output_paths import output_component
from .comfort_pmv import pmv_ppd
from .overheating import FREE_RUNNING, TM52_OUTPUTS, is_free_running, tm52_criteria
from .streams import sha256
from .tables import MissingInput, record

SENSOR_UNITS = {"air_temperature_C": "C", "mean_radiant_temperature_C": "C", "relative_humidity_pct": "%",
                "air_speed_m_s": "m/s", "co2_ppm": "ppm", "voc": None}
SENSOR_COLUMNS = ("series_id", "building_id", "zone_id", "quantity", "unit", "timezone", "file")
COMFORT_KEYS = {"enabled", "met", "clo", "air_speed_m_s", "occupied", "pmv_band", "overheating_threshold_C",
                "heating_season", "contract_band_C", "weather_epw"}
EXCEEDANCE_OUTPUTS = ("hours_outside", "hours_above", "percent_outside", "percent_inside")
BAND_SETTINGS = ("pmv_band", "overheating_threshold_C", "contract_band_C")
TR_ASSUMED = "tr_assumed_equal_ta"
PARTIAL = "partial_coverage"


@dataclass(frozen=True)
class Comfort:
    enabled: bool
    met: float = 1.2
    clo_heating: float = 1.0
    clo_cooling: float = 0.5
    air_speed: float = 0.1
    weekday: tuple | None = None
    weekend: tuple | None = None
    pmv_band: tuple = (-0.3, 0.3)
    overheating_threshold: float = 26.0
    heating_season: tuple = (288, 120)
    contract_band: tuple | None = None
    weather_epw: Path | None = None


def _number(value, label, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value):
        raise ValueError(f"comfort.{label} must be a finite number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"comfort.{label} must lie in [{low}, {high}]")
    return float(value)


def _hours(value, label):
    if (not isinstance(value, list) or len(value) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value)
            or not 0 <= value[0] < value[1] <= 24):
        raise ValueError(f"comfort.{label} must be [start, end] hours with 0 <= start < end <= 24")
    return (float(value[0]), float(value[1]))


def parse_comfort(data, base: Path) -> Comfort:
    """Validate the ``comfort`` settings block; ``{"enabled": false}`` needs nothing else."""
    if data is None:
        return Comfort(False)
    if not isinstance(data, dict) or set(data) - COMFORT_KEYS:
        raise ValueError(f"comfort: unknown fields {sorted(set(data or {}) - COMFORT_KEYS)}")
    if type(data.get("enabled")) is not bool:
        raise ValueError("comfort.enabled must be true or false")
    if not data["enabled"] and set(data) == {"enabled"}:
        return Comfort(False)  # comfort off: no assumption is needed
    missing = {"met", "clo", "air_speed_m_s", "occupied", "pmv_band", "overheating_threshold_C",
               "heating_season"} - set(data)
    if missing:
        raise ValueError(f"comfort: missing fields {sorted(missing)}")
    clo = data["clo"]
    if not isinstance(clo, dict) or set(clo) != {"heating_season", "cooling_season"}:
        raise ValueError("comfort.clo needs heating_season and cooling_season")
    occupied = data["occupied"]
    if not isinstance(occupied, dict) or set(occupied) != {"weekday", "weekend"}:
        raise ValueError("comfort.occupied needs weekday and weekend")
    weekday = _hours(occupied["weekday"], "occupied.weekday")
    weekend = None if occupied["weekend"] is None else _hours(occupied["weekend"], "occupied.weekend")
    band = data["pmv_band"]
    if not isinstance(band, list) or len(band) != 2:
        raise ValueError("comfort.pmv_band must be [low, high]")
    low, high = _number(band[0], "pmv_band", -3, 3), _number(band[1], "pmv_band", -3, 3)
    if low >= high:
        raise ValueError("comfort.pmv_band must have low < high")
    season = data["heating_season"]
    if (not isinstance(season, list) or len(season) != 2
            or any(type(day) is not int or not 1 <= day <= 365 for day in season)):
        raise ValueError("comfort.heating_season must be [first day, last day] in 1-365")
    contract = data.get("contract_band_C")
    if contract is not None:
        if not isinstance(contract, list) or len(contract) != 2:
            raise ValueError("comfort.contract_band_C must be [low, high] or null")
        contract = (_number(contract[0], "contract_band_C"), _number(contract[1], "contract_band_C"))
        if contract[0] >= contract[1]:
            raise ValueError("comfort.contract_band_C must have low < high")
    weather = data.get("weather_epw")
    weather_path = None
    if weather is not None:
        if not isinstance(weather, str) or not weather.strip():
            raise ValueError("comfort.weather_epw must be a path or null")
        weather_path = (base / weather).resolve()
        if not weather_path.is_file():
            raise ValueError(f"comfort.weather_epw: file not found: {weather_path}")
    return Comfort(data["enabled"], _number(data["met"], "met", 0.8, 4.0),
                   _number(clo["heating_season"], "clo.heating_season", 0, 2),
                   _number(clo["cooling_season"], "clo.cooling_season", 0, 2),
                   _number(data["air_speed_m_s"], "air_speed_m_s", 0, 1), weekday, weekend, (low, high),
                   _number(data["overheating_threshold_C"], "overheating_threshold_C"), tuple(season), contract,
                   weather_path)


# --- calendar --------------------------------------------------------------------

def occupied_mask(times: pd.DatetimeIndex, comfort: Comfort) -> np.ndarray:
    """Occupied steps from local wall-clock times: Monday-Friday weekday hours, else weekend hours."""
    hour = times.hour + times.minute / 60.0
    weekend = times.dayofweek >= 5
    mask = np.zeros(len(times), dtype=bool)
    if comfort.weekday is not None:
        mask |= ~weekend & (hour >= comfort.weekday[0]) & (hour < comfort.weekday[1])
    if comfort.weekend is not None:
        mask |= weekend & (hour >= comfort.weekend[0]) & (hour < comfort.weekend[1])
    return mask


def heating_days(times: pd.DatetimeIndex, season: tuple) -> np.ndarray:
    """Whether each step lies in the heating season [first, last] day of year (may wrap)."""
    day = np.minimum(times.dayofyear, 365)
    first, last = season
    return (day >= first) & (day <= last) if first <= last else (day >= first) | (day <= last)


# --- streams ---------------------------------------------------------------------

def zone_labels(facts, building_id: str) -> dict[str, float]:
    """Zone id -> zone net area from the facts zone rows."""
    rows = facts.zones[facts.zones.building_id == building_id] if facts is not None else None
    if rows is None or rows.empty:
        raise MissingInput("comfort KPIs need the zone rows of building_facts.csv")
    rows = rows[rows.fact_id == "net_conditioned_area_m2"]
    return dict(zip(rows.zone_id, rows.value.astype(float)))


def dynamic_series(run, facts) -> tuple[dict, dict]:
    """Per (building, zone): frame with ta, tr, top, rh [%]; and the file hashes read."""
    model = run.selection.model
    if not model.startswith("Dynamic_RC "):
        return {}, {}
    network = model.split()[-1]
    folder = Path(run.selection.results)
    series, hashes = {}, {}
    for building_id in sorted(run.annual.building_id.unique()):
        path = folder / "cases" / output_component(building_id) / output_component(f"Dynamic_RC_{network}") / \
            "thermal_dynamic.csv"
        if not path.is_file():
            raise FileNotFoundError(f"run {run.run_id}: missing {path}")
        hashes[str(path)] = sha256(path)
        frame = pd.read_csv(path, parse_dates=["time"], index_col="time")
        zones = zone_labels(facts, building_id)
        for zone_id in zones:
            prefix = f"zone_{zone_id}_"
            if f"{prefix}air_temperature" not in frame:
                if len(zones) != 1:
                    raise ValueError(f"run {run.run_id}: no series for zone {zone_id} of building {building_id}")
                prefix = ""
            columns = {f"{prefix}air_temperature": "ta", f"{prefix}mean_radiant_temperature": "tr",
                       f"{prefix}operative_temperature": "top", f"{prefix}relative_humidity": "rh"}
            missing = set(columns) - set(frame)
            if missing:
                raise ValueError(f"run {run.run_id}: thermal_dynamic.csv lacks {sorted(missing)}")
            zone = frame[list(columns)].rename(columns=columns)
            zone["rh"] = zone["rh"] * 100.0  # the export holds a fraction
            series[(building_id, zone_id)] = zone
    return series, hashes


def read_sensors(registry: Path) -> tuple[dict, dict, set]:
    """Per (building, zone): hourly local-time frame of the quantities; file hashes; assumption flags."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    table = pd.read_csv(registry, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if tuple(table.columns) != SENSOR_COLUMNS:
        raise ValueError(f"sensors: columns must be exactly {list(SENSOR_COLUMNS)}")
    table = table.apply(lambda column: column.str.strip())
    if table.series_id.duplicated().any() or table.series_id.eq("").any():
        raise ValueError("sensors: series_id must be unique and non-empty")
    if not table.quantity.isin(list(SENSOR_UNITS)).all():
        raise ValueError(f"sensors: quantity must be one of {list(SENSOR_UNITS)}")
    hashes = {str(registry): sha256(registry)}
    grouped: dict = {}
    for item in table.itertuples():
        expected = SENSOR_UNITS[item.quantity]
        if expected is not None and item.unit != expected:
            raise ValueError(f"sensors: {item.series_id} must be in {expected}, not {item.unit}")
        try:
            zone = ZoneInfo(item.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"sensors: unknown time zone {item.timezone!r}") from error
        path = (registry.parent / item.file).resolve()
        if not path.is_file():
            raise ValueError(f"sensors: file not found: {path}")
        hashes[str(path)] = sha256(path)
        data = pd.read_csv(path, dtype={"quality": str}, keep_default_na=False)
        if list(data.columns) != ["time", "value", "quality"]:
            raise ValueError(f"sensors: {path.name} needs columns time, value, quality")
        times = pd.to_datetime(data.time, utc=False, format="ISO8601")
        if getattr(times.dt, "tz", None) is None:
            try:
                local = times.dt.tz_localize(zone, ambiguous="raise", nonexistent="raise")
            except (ValueError, TypeError) as error:
                raise ValueError(f"sensors: {path.name} has local times that do not exist or repeat at a clock "
                                 "change; give time stamps with a UTC offset, or a fixed-offset time zone such "
                                 "as Etc/GMT-1") from error
        else:
            local = times.dt.tz_convert(zone)
        values = pd.to_numeric(data.value, errors="coerce")
        keep = data.quality.eq("ok") & values.notna()
        frame = pd.DataFrame({"time": local[keep].dt.tz_localize(None).dt.floor("h"), "value": values[keep]})
        hourly = frame.groupby("time").value.mean()
        key = (item.building_id, item.zone_id)
        if item.quantity in grouped.setdefault(key, {}):
            raise ValueError(f"sensors: two {item.quantity} series for building {key[0]} zone {key[1]}")
        grouped[key][item.quantity] = hourly
    series, flags = {}, set()
    for key, quantities in grouped.items():
        frame = pd.DataFrame(quantities)
        if "air_temperature_C" not in frame:
            continue  # no comfort quantity in this zone
        out = pd.DataFrame({"ta": frame["air_temperature_C"]})
        if "mean_radiant_temperature_C" in frame:
            out["tr"] = frame["mean_radiant_temperature_C"]
        else:
            out["tr"] = out["ta"]
            flags.add(key)
        out["top"] = (out["ta"] + out["tr"]) / 2.0
        out["rh"] = frame["relative_humidity_pct"] if "relative_humidity_pct" in frame else np.nan
        if "air_speed_m_s" in frame:
            out["vel"] = frame["air_speed_m_s"]
        series[key] = out
    return series, hashes, flags


# --- evaluation ------------------------------------------------------------------

def _year_index(year: int) -> pd.DatetimeIndex:
    return pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="h", inclusive="left")


def quantity(frame: pd.DataFrame, name: str, comfort: Comfort, outdoor=None) -> tuple[pd.Series, pd.Series]:
    """(value per step, evaluable flag per step) of a comfort quantity."""
    if name == "pmv":
        clo = np.where(heating_days(frame.index, comfort.heating_season), comfort.clo_heating, comfort.clo_cooling)
        vel = frame["vel"].to_numpy() if "vel" in frame else comfort.air_speed
        pmv, _, valid = pmv_ppd(frame.ta, frame.tr, vel, frame.rh, comfort.met, clo)
        return pd.Series(pmv, index=frame.index), pd.Series(valid, index=frame.index)
    if name in ("operative_temperature", "air_temperature"):
        values = frame["top" if name == "operative_temperature" else "ta"]
        return values, values.notna()
    if name == "adaptive_category":
        from dt_prototype.Dynamic_RC.postprocessing.comfort import en16798_category_series
        if outdoor is None:
            raise MissingInput("comfort.weather_epw is needed for the EN 16798-1 adaptive categories")
        categories = en16798_category_series(frame["top"], outdoor)
        return categories.astype(float), pd.Series(True, index=frame.index)
    raise ValueError(f"unknown comfort quantity {name!r}")


def evaluate_zone(values: pd.Series, evaluable: pd.Series, occupied: np.ndarray, row, comfort: Comfort,
                  expected_occupied_hours: float, step_hours: float, outdoor: pd.Series | None = None):
    """(value, coverage) of one zone-year."""
    output = row.params["output"]
    if output in TM52_OUTPUTS:
        outdoor = outdoor.reindex(values.index)
        if outdoor.isna().any():
            raise ValueError("comfort.weather_epw does not cover the time steps of the run")
        result = tm52_criteria(values.index, values.where(evaluable), outdoor, occupied, step_hours)
        return result[output], 1.0 if result["hours"] > 0 else 0.0
    use = occupied & evaluable.to_numpy()
    numbers = values.to_numpy()[use]
    hours = use.sum() * step_hours
    coverage = hours / expected_occupied_hours if expected_occupied_hours > 0 else np.nan
    if row.numerator.column == "adaptive_category":
        outside = numbers > 2  # outside EN 16798-1 category II
    else:
        setting = row.params["band_setting"]
        band = {"pmv_band": comfort.pmv_band, "contract_band_C": comfort.contract_band,
                "overheating_threshold_C": (comfort.overheating_threshold, np.inf)}[setting]
        if band is None:
            raise MissingInput(f"comfort.{setting} is not set")
        if output == "hours_above":
            outside = numbers > band[0]
        else:
            outside = (numbers < band[0]) | (numbers > band[1])
    if output in ("hours_outside", "hours_above"):
        return float(outside.sum() * step_hours), coverage
    if hours == 0:
        return np.nan, coverage
    share = outside.mean() * 100.0
    return float(share if output == "percent_outside" else 100.0 - share), coverage


def comfort_rows(row, ctx) -> list[dict]:
    """KPI rows of one exceedance catalogue row (zones, buildings, portfolio)."""
    comfort = ctx.comfort
    stream = row.numerator.stream
    sources = []  # (identity, series dict, flags)
    if stream == "thermal.dynamic":
        for run in ctx.runs:
            series, hashes = dynamic_series(run, ctx.facts)
            ctx.extra_hashes.update(hashes)
            if series:
                identity = dict(scenario_id=run.selection.scenario_id, sample_id=run.selection.sample_id,
                                source_run_id=run.run_id, model=run.selection.model,
                                representation="|".join(sorted(run.annual.representation.unique())),
                                resolution="dynamic")
                sources.append((identity, series, set(), run))
        if not sources:
            raise MissingInput("no Dynamic_RC energy run with thermal_dynamic.csv in settings")
        if row.params.get("free_running"):
            sources = [source for source in sources if is_free_running(source[3])]
            if not sources:
                raise MissingInput(FREE_RUNNING)
    else:
        if ctx.sensors is None:
            raise MissingInput("no sensors registry in settings")
        series, flags = ctx.sensors
        sources.append((dict(source_run_id="sensors", resolution="hourly"), series, flags, None))
    outdoor = None
    records = []
    for identity, series, flags, run in sources:
        tm52 = row.params["output"] in TM52_OUTPUTS
        if row.numerator.column == "adaptive_category" or tm52:
            outdoor = ctx.outdoor_temperature(run)
        per_building: dict = {}
        for (building_id, zone_id), frame in sorted(series.items()):
            if run is None:
                zones = zone_labels(ctx.facts, building_id) if zone_id else {}
            else:
                zones = zone_labels(ctx.facts, building_id)
            area = zones.get(zone_id) if zone_id else float(ctx.facts.area(ctx.settings.area_basis)[building_id])
            if area is None:
                raise ValueError(f"comfort: zone {zone_id} of building {building_id} is not in building_facts.csv")
            values, evaluable = quantity(frame, row.numerator.column, comfort, outdoor)
            for year in sorted(set(frame.index.year)):
                in_year = frame.index.year == year
                times = frame.index[in_year]
                step = (times[1] - times[0]).total_seconds() / 3600.0 if len(times) > 1 else 1.0
                occupied = occupied_mask(times, comfort)
                full = _year_index(year)
                expected = occupied_mask(full, comfort).sum() * 1.0 if run is None else occupied.sum() * step
                value, coverage = evaluate_zone(values[in_year], evaluable[in_year], occupied, row, comfort,
                                                expected, step, outdoor)
                status = "complete" if coverage >= 1 - 1e-12 else PARTIAL
                if (building_id, zone_id) in flags and row.numerator.column != "adaptive_category":
                    status = TR_ASSUMED if status == "complete" else f"{status};{TR_ASSUMED}"
                if zone_id:
                    records.append(record(row, "zone", row.unit, value, status, building_id=building_id,
                                          zone_id=zone_id, period=str(year), coverage=coverage, **identity))
                per_building.setdefault((building_id, str(year)), []).append((value, coverage, area, status))
        totals: dict = {}
        for (building_id, year), parts in sorted(per_building.items()):
            weights = np.array([p[2] for p in parts])
            values = np.array([p[0] for p in parts])
            value = _combine(values, weights, tm52)
            coverage = float(np.sum(np.array([p[1] for p in parts]) * weights) / weights.sum())
            statuses = sorted({s for p in parts for s in p[3].split(";")} - {"complete"})
            status = ";".join(statuses) or "complete"
            records.append(record(row, "building", row.unit, value, status, building_id=building_id, period=year,
                                  coverage=coverage, **identity))
            area = float(ctx.facts.area(ctx.settings.area_basis)[building_id])
            totals.setdefault(year, []).append((value, coverage, area, status))
        if "portfolio" in row.scopes:
            for year, parts in sorted(totals.items()):
                weights = np.array([p[2] for p in parts])
                values = np.array([p[0] for p in parts])
                value = _combine(values, weights, tm52)
                coverage = float(np.sum(np.array([p[1] for p in parts]) * weights) / weights.sum())
                statuses = sorted({s for p in parts for s in p[3].split(";")} - {"complete"})
                records.append(record(row, "portfolio", row.unit, value, ";".join(statuses) or "complete",
                                      period=year, coverage=coverage, **identity))
    return records


def _combine(values: np.ndarray, weights: np.ndarray, worst: bool) -> float:
    """Area-weighted mean, or the maximum (worst) for TM52 values; blank if any part is blank."""
    if not np.isfinite(values).all():
        return np.nan
    return float(values.max()) if worst else float(np.sum(values * weights) / weights.sum())
