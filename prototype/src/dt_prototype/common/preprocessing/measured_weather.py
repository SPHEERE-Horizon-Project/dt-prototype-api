"""Measured-year weather: an hourly station CSV converted to an EPW the engines can read.

``dt-weather-from-measured --config <json> --output <new dir>`` reads an hourly
CSV (``time, temperature_C, relative_humidity_pct, ghi_Wm2, wind_speed_m_s``;
optional ``dni_Wm2`` with ``dhi_Wm2``, and ``pressure_Pa``) and writes
``weather.epw`` (the 8760-hour contract of ``preprocessing/weather.py``),
``weather_report.json`` and ``manifest.json``.
``dt-weather-from-measured --diagnose <file.epw>`` prints the timing diagnostic
of any EPW.

Time. Stamps are read with the ``clock`` of the inverse layer (offset stamps, or
naive stamps in the clock's time zone; ambiguous or missing civil hours are
refused) and converted to the local standard time of the base EPW. The
``timestamp_convention`` says which instant a value represents relative to its
stamp: ``interval_end`` (the hour ending at the stamp, as in EPW; default),
``interval_start`` (the hour starting at it) or ``instantaneous`` (the stamp
itself); ``time_shift_min`` adds any other offset. EPW hours are averages
centred at HH:30, where the engines place the sun, so every value must end up
at a half hour: on-the-hour instantaneous samples need ``time_shift_min`` of
+30 or -30, which the user chooses.

Calendar. Rows outside ``year`` are left out and counted; 29 February is
dropped and counted. A run of missing hours no longer than ``max_gap_hours`` is
filled linearly and counted; a longer run, or one touching the start or end of
the year, stops the conversion.

Irradiance. Without measured direct and diffuse, global horizontal irradiance is
split with a named model (``erbs`` only in this version: Erbs, Klein and Duffie,
1982). k_t = G / (G_on sin h), with the sun elevation h from ``solar_position``
at the hour centre and G_on = 1367 W/m2 x Spencer's (1971) eccentricity factor.
Direct normal = (G - G_d) / sin h, capped at G_on (the diffuse part then takes
the remainder), so direct on horizontal + diffuse = global at every hour. Below
``min_sun_elevation_deg`` all global is diffuse; the value must be at least 1
because the engines ignore beam radiation at or below 1 degree.

Timing diagnostic. The report gives the closure ratio (direct normal x sin h +
diffuse) / global for morning and afternoon hours and the centroid of global
irradiance relative to solar noon, for shifts of the sun time; for a conversion
it compares the three conventions (by closure when direct and diffuse are
measured, by the centroid otherwise) and recommends one. It never switches.

Other EPW fields and the header lines are copied from a declared base EPW and
listed in the report. The dew point is derived from temperature and humidity
with the saturation pressure used in ``preprocessing/weather.py``; no engine
reads it.
"""
from __future__ import annotations

import argparse
import calendar
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from dt_prototype import __version__
from dt_prototype.common.json_io import load_json
from dt_prototype.common.preprocessing.weather import _EPW_COLUMNS, read_epw, solar_position

SCHEMA_VERSION = "1.0"
CONFIG_KEYS = {"schema_version", "description", "measured_csv", "base_epw", "year", "clock", "timestamp_convention",
               "time_shift_min", "max_gap_hours", "irradiance"}
IRRADIANCE_KEYS = {"split_model", "min_sun_elevation_deg", "max_clearness_index"}
# Minutes from the stamp to the instant the value represents.
CONVENTIONS = {"interval_end": -30, "interval_start": 30, "instantaneous": 0}
REQUIRED = ("time", "temperature_C", "relative_humidity_pct", "ghi_Wm2", "wind_speed_m_s")
OPTIONAL = ("dni_Wm2", "dhi_Wm2", "pressure_Pa")
SOLAR_CONSTANT_W_M2 = 1367.0
# EPW fields written from the measured data (0-based positions, as in preprocessing/weather.py).
WRITTEN = {"temperature_C": _EPW_COLUMNS["temp_air"], "dew_point_C": _EPW_COLUMNS["temp_dew"],
           "relative_humidity_pct": _EPW_COLUMNS["relative_humidity"], "pressure_Pa": _EPW_COLUMNS["pressure"],
           "ghi_Wm2": _EPW_COLUMNS["ghi"], "dni_Wm2": _EPW_COLUMNS["dni"], "dhi_Wm2": _EPW_COLUMNS["dhi"],
           "wind_speed_m_s": _EPW_COLUMNS["wind_speed"]}
EPW_FIELDS = (
    "year", "month", "day", "hour", "minute", "data_source_flags", "dry_bulb_C", "dew_point_C",
    "relative_humidity_pct", "pressure_Pa", "extraterrestrial_horizontal_Wh_m2", "extraterrestrial_normal_Wh_m2",
    "horizontal_infrared_Wh_m2", "global_horizontal_Wh_m2", "direct_normal_Wh_m2", "diffuse_horizontal_Wh_m2",
    "global_illuminance_lux", "direct_illuminance_lux", "diffuse_illuminance_lux", "zenith_luminance_cd_m2",
    "wind_direction_deg", "wind_speed_m_s", "total_sky_cover", "opaque_sky_cover", "visibility_km",
    "ceiling_height_m", "present_weather_observation", "present_weather_codes", "precipitable_water_mm",
    "aerosol_optical_depth", "snow_depth_cm", "days_since_last_snowfall", "albedo", "liquid_precipitation_mm",
    "liquid_precipitation_h")
BOUNDS = {"temperature_C": (-70, 70), "relative_humidity_pct": (0, 100), "pressure_Pa": (31000, 120000),
          "ghi_Wm2": (0, 9998), "dni_Wm2": (0, 9998), "dhi_Wm2": (0, 9998), "wind_speed_m_s": (0, 40)}
DIAGNOSTIC_SHIFTS_MIN = (-60, -30, 0, 30, 60)
DIAGNOSTIC_MIN_ELEVATION_DEG = 5.0
DIAGNOSTIC_MIN_GHI_W_M2 = 20.0
REPORT, EPW_NAME = "weather_report.json", "weather.epw"


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --------------------------------------------------------------------------------------------- #
# Solar quantities and the irradiance split
# --------------------------------------------------------------------------------------------- #
def extraterrestrial_normal(day_of_year) -> np.ndarray:
    """G_on [W/m2]: solar constant x Spencer (1971) eccentricity factor (Duffie and Beckman eq. 1.4.1b)."""
    gamma = 2.0 * np.pi * (np.asarray(day_of_year, dtype=float) - 1.0) / 365.0
    factor = (1.000110 + 0.034221 * np.cos(gamma) + 0.001280 * np.sin(gamma)
              + 0.000719 * np.cos(2 * gamma) + 0.000077 * np.sin(2 * gamma))
    return SOLAR_CONSTANT_W_M2 * factor


def erbs_diffuse_fraction(kt) -> np.ndarray:
    """Erbs, Klein and Duffie (1982): hourly diffuse fraction G_d / G from the clearness index k_t."""
    kt = np.asarray(kt, dtype=float)
    middle = 0.9511 - 0.1604 * kt + 4.388 * kt ** 2 - 16.638 * kt ** 3 + 12.336 * kt ** 4
    return np.where(kt <= 0.22, 1.0 - 0.09 * kt, np.where(kt <= 0.80, middle, 0.165))


SPLIT_MODELS = {"erbs": erbs_diffuse_fraction}


def split_global(ghi, elevation_deg, day_of_year, model="erbs", min_sun_elevation_deg=5.0,
                 max_clearness_index=1.0) -> tuple[np.ndarray, np.ndarray, dict]:
    """Direct normal and diffuse horizontal [W/m2] from global horizontal; returns (dni, dhi, counts)."""
    if model not in SPLIT_MODELS:
        raise ValueError(f"split_model must be one of {sorted(SPLIT_MODELS)}")
    ghi = np.asarray(ghi, dtype=float)
    elevation = np.asarray(elevation_deg, dtype=float)
    g_on = extraterrestrial_normal(day_of_year)
    up = elevation >= min_sun_elevation_deg
    sin_h = np.where(up, np.sin(np.radians(elevation)), 1.0)
    kt = np.where(up, ghi / (g_on * sin_h), 0.0)
    clipped = up & (kt > max_clearness_index)
    fraction = SPLIT_MODELS[model](np.minimum(kt, max_clearness_index))
    dhi = np.where(up, fraction * ghi, ghi)
    dni = np.where(up, (ghi - dhi) / sin_h, 0.0)
    capped = up & (dni > g_on)
    dni = np.where(capped, g_on, dni)
    dhi = np.where(capped, ghi - g_on * sin_h, dhi)
    counts = dict(hours_with_global=int((ghi > 0).sum()),
                  hours_below_min_elevation_with_global=int(((~up) & (ghi > 0)).sum()),
                  hours_clearness_above_max=int(clipped.sum()), hours_direct_capped=int(capped.sum()))
    return dni, dhi, counts


# --------------------------------------------------------------------------------------------- #
# Timing diagnostic
# --------------------------------------------------------------------------------------------- #
def elevation_at(instants: pd.DatetimeIndex, latitude: float, longitude: float, tz_hours: float) -> np.ndarray:
    """Sun elevation [deg] at local-standard-time instants, with the equations of ``solar_position``."""
    instants = pd.DatetimeIndex(instants)
    if len(instants) < 2 or (instants[1] - instants[0]) != pd.Timedelta(hours=1):
        raise ValueError("an hourly sequence of instants is required")
    # solar_position evaluates at stamp + half a step (30 min for hourly stamps).
    elevation, _ = solar_position(instants - pd.Timedelta(minutes=30), latitude, longitude, tz_hours)
    return elevation


def _solar_hour(instants: pd.DatetimeIndex, longitude: float, tz_hours: float) -> np.ndarray:
    gamma = 2.0 * np.pi * (instants.dayofyear.to_numpy() - 1) / 365.0
    eot = 229.18 * (0.000075 + 0.001868 * np.cos(gamma) - 0.032077 * np.sin(gamma)
                    - 0.014615 * np.cos(2 * gamma) - 0.04089 * np.sin(2 * gamma))
    hour = instants.hour.to_numpy() + instants.minute.to_numpy() / 60.0
    return hour + eot / 60.0 + (longitude - 15.0 * tz_hours) / 15.0


def timing_metrics(instants, ghi, dni, dhi, latitude, longitude, tz_hours) -> dict:
    """Closure (morning, afternoon) and global centroid for values that represent ``instants`` (LST)."""
    instants = pd.DatetimeIndex(instants)
    ghi = np.asarray(ghi, dtype=float)
    elevation = elevation_at(instants, latitude, longitude, tz_hours)
    solar = _solar_hour(instants, longitude, tz_hours)
    positive = ghi > 0
    result = dict(centroid_minus_solar_noon_min=(
        float(np.sum(ghi[positive] * (solar[positive] - 12.0)) / ghi[positive].sum() * 60.0)
        if positive.any() else None))
    use = (elevation >= DIAGNOSTIC_MIN_ELEVATION_DEG) & (ghi >= DIAGNOSTIC_MIN_GHI_W_M2)
    result["hours_used_for_closure"] = int(use.sum())
    if dni is None:
        result.update(closure_morning=None, closure_afternoon=None)
        return result
    modelled = np.asarray(dni, dtype=float) * np.sin(np.radians(elevation)) + np.asarray(dhi, dtype=float)
    for name, mask in (("closure_morning", use & (solar < 12.0)), ("closure_afternoon", use & (solar >= 12.0))):
        total = ghi[mask].sum()
        result[name] = float(modelled[mask].sum() / total) if total > 0 else None
    return result


def closure_score(metrics: dict) -> float:
    if metrics["closure_morning"] is None or metrics["closure_afternoon"] is None:
        return math.inf
    return max(abs(metrics["closure_morning"] - 1.0), abs(metrics["closure_afternoon"] - 1.0))


def centroid_score(metrics: dict) -> float:
    value = metrics["centroid_minus_solar_noon_min"]
    return math.inf if value is None else abs(value)


def diagnose_epw(path: str | Path, year: int = 2023) -> dict:
    """Timing diagnostic of an existing EPW for shifts of the sun time against the reader's convention."""
    df, meta = read_epw(path, year)
    centres = df.index + pd.Timedelta(minutes=30)
    shifts = {str(shift): timing_metrics(centres + pd.Timedelta(minutes=shift), df.ghi, df.dni, df.dhi,
                                         meta["latitude"], meta["longitude"], meta["timezone"])
              for shift in DIAGNOSTIC_SHIFTS_MIN}
    return dict(file=str(Path(path).resolve()), sha256=_sha256(path), location=meta,
                reader_convention="EPW hour ending at the stamp; sun at the hour centre",
                shifts_min=shifts,
                best_shift_by_closure_min=int(min(shifts, key=lambda key: closure_score(shifts[key]))),
                best_shift_by_centroid_min=int(min(shifts, key=lambda key: centroid_score(shifts[key]))),
                note=("a positive shift evaluates the sun later than the reader does; a morning/afternoon "
                      "closure asymmetry means the file's time convention differs from the reader's; "
                      "the diagnostic reports, it does not correct"))


def epw_to_measured(path: str | Path, year: int, components: bool = True) -> pd.DataFrame:
    """The measured-CSV form of an EPW (hour-ending stamps with the file's UTC offset), for checks.

    ``components=False`` leaves out direct and diffuse, as a station with a pyranometer only would.
    """
    if calendar.isleap(year):
        raise ValueError("epw_to_measured needs a non-leap year")
    df, meta = read_epw(path, 2023)
    hours = pd.date_range(f"{year}-01-01 01:00", periods=8760, freq="h")
    offset = meta["timezone"]
    sign, minutes = ("+" if offset >= 0 else "-"), int(round(abs(offset) * 60))
    suffix = f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"
    frame = pd.DataFrame({"time": [f"{stamp:%Y-%m-%dT%H:%M:%S}{suffix}" for stamp in hours],
                          "temperature_C": df.temp_air.to_numpy(),
                          "relative_humidity_pct": np.round(df.relative_humidity.to_numpy() * 100.0, 10),
                          "ghi_Wm2": df.ghi.to_numpy(), "wind_speed_m_s": df.wind_speed.to_numpy(),
                          "pressure_Pa": df.pressure.to_numpy()})
    if components:
        frame["dni_Wm2"], frame["dhi_Wm2"] = df.dni.to_numpy(), df.dhi.to_numpy()
    return frame


# --------------------------------------------------------------------------------------------- #
# Configuration and measured data
# --------------------------------------------------------------------------------------------- #
def _number(value, label, low=None, high=None, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    if integer and int(value) != value:
        raise ValueError(f"{label} must be a whole number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{label} must be between {low} and {high}")
    return int(value) if integer else float(value)


def load_config(path: str | Path) -> dict:
    """Read and validate a measured-weather configuration; paths become absolute."""
    from dt_prototype.Inverse_models.data import validate_clock
    path = Path(path).resolve()
    data = load_json(path)
    if not isinstance(data, dict) or set(data) - CONFIG_KEYS:
        raise ValueError(f"measured weather: unknown fields {sorted(set(data or {}) - CONFIG_KEYS)}")
    missing = {"schema_version", "measured_csv", "base_epw", "year", "clock", "max_gap_hours"} - set(data)
    if missing:
        raise ValueError(f"measured weather: missing fields {sorted(missing)}")
    if data["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"measured weather: schema_version must be {SCHEMA_VERSION!r}")
    config = dict(path=path, description=data.get("description", ""))
    for key in ("measured_csv", "base_epw"):
        if not isinstance(data[key], str) or not (path.parent / data[key]).is_file():
            raise ValueError(f"measured weather: {key} must be an existing file")
        config[key] = (path.parent / data[key]).resolve()
    config["year"] = _number(data["year"], "year", 1, 9998, integer=True)
    config["clock"] = validate_clock(data["clock"])
    convention = data.get("timestamp_convention", "interval_end")
    if convention not in CONVENTIONS:
        raise ValueError(f"timestamp_convention must be one of {list(CONVENTIONS)}")
    config["timestamp_convention"] = convention
    config["time_shift_min"] = _number(data.get("time_shift_min", 0), "time_shift_min", -720, 720, integer=True)
    config["max_gap_hours"] = _number(data["max_gap_hours"], "max_gap_hours", 0, 168, integer=True)
    irradiance = data.get("irradiance", {})
    if not isinstance(irradiance, dict) or set(irradiance) - IRRADIANCE_KEYS:
        raise ValueError(f"irradiance: allowed fields are {sorted(IRRADIANCE_KEYS)}")
    model = irradiance.get("split_model", "erbs")
    if model not in SPLIT_MODELS:
        raise ValueError(f"irradiance.split_model must be one of {sorted(SPLIT_MODELS)}")
    config["irradiance"] = dict(
        split_model=model,
        min_sun_elevation_deg=_number(irradiance.get("min_sun_elevation_deg", 5.0), "min_sun_elevation_deg", 1, 30),
        max_clearness_index=_number(irradiance.get("max_clearness_index", 1.0), "max_clearness_index", 0.8, 1.5))
    return config


def read_measured(path: Path, clock: dict) -> tuple[pd.DataFrame, pd.DatetimeIndex]:
    """Strict read of the hourly CSV; blank cells are missing values, anything else must be a number."""
    from dt_prototype.Inverse_models.data import csv, timestamps
    raw = csv(path)
    columns = set(raw)
    if not set(REQUIRED) <= columns or columns - set(REQUIRED) - set(OPTIONAL):
        raise ValueError(f"{path.name}: missing columns {sorted(set(REQUIRED) - columns)}, "
                         f"unknown columns {sorted(columns - set(REQUIRED) - set(OPTIONAL))}")
    if ("dni_Wm2" in columns) != ("dhi_Wm2" in columns):
        raise ValueError(f"{path.name}: supply both dni_Wm2 and dhi_Wm2, or neither")
    times = timestamps(raw["time"], clock)
    values = {}
    for column in [c for c in raw.columns if c != "time"]:
        text = raw[column].astype(str).str.strip()
        number = pd.to_numeric(text.where(text != "", None), errors="coerce")
        bad = number.isna() & (text != "")
        if bad.any():
            raise ValueError(f"{path.name}: {column} is not a number in data row {int(np.flatnonzero(bad)[0]) + 1}")
        low, high = BOUNDS[column]
        out = number.notna() & ~number.between(low, high)
        if out.any():
            raise ValueError(f"{path.name}: {column} outside [{low}, {high}] in data row {int(np.flatnonzero(out)[0]) + 1}")
        values[column] = number.to_numpy(dtype=float)
    if "relative_humidity_pct" in values and (values["relative_humidity_pct"] == 0).any():
        raise ValueError(f"{path.name}: relative_humidity_pct must be above 0 to derive the dew point")
    return pd.DataFrame(values), times


def _fill_gaps(series: np.ndarray, max_gap: int, label: str, index: pd.DatetimeIndex) -> tuple[np.ndarray, dict]:
    missing = np.isnan(series)
    if not missing.any():
        return series, dict(hours_filled=0, longest_gap_h=0)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], missing.astype(int), [0]))))
    runs = list(zip(edges[::2], edges[1::2]))
    for start, end in runs:
        if start == 0 or end == len(series):
            raise ValueError(f"{label}: missing hours at the {'start' if start == 0 else 'end'} of the year "
                             f"({index[start]:%Y-%m-%d %H:%M}); they cannot be interpolated")
        if end - start > max_gap:
            raise ValueError(f"{label}: gap of {end - start} h from {index[start]:%Y-%m-%d %H:%M} (LST hour start) "
                             f"exceeds max_gap_hours = {max_gap}")
    positions = np.arange(len(series))
    filled = series.copy()
    filled[missing] = np.interp(positions[missing], positions[~missing], series[~missing])
    return filled, dict(hours_filled=int(missing.sum()), longest_gap_h=int(max(end - start for start, end in runs)))


def dew_point(temperature_C, relative_humidity_pct) -> np.ndarray:
    """Dew point over water [C] from the saturation pressure correlation of preprocessing/weather.py."""
    t = np.asarray(temperature_C, dtype=float)
    rh = np.asarray(relative_humidity_pct, dtype=float) / 100.0
    p_sat = np.where(t > 0.0, 610.5 * np.exp(17.269 * t / (237.3 + t)), 610.5 * np.exp(21.875 * t / (265.5 + t)))
    x = np.log(rh * p_sat / 610.5)
    return 237.3 * x / (17.269 - x)


def _text(value: float) -> str:
    value = float(value) + 0.0  # no negative zero
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


# --------------------------------------------------------------------------------------------- #
# Conversion
# --------------------------------------------------------------------------------------------- #
def convert(config: dict) -> tuple[list[str], dict]:
    """EPW lines and the report for a validated configuration (no files written)."""
    year = config["year"]
    base_lines = config["base_epw"].read_text(encoding="latin-1").splitlines()
    base_df, meta = read_epw(config["base_epw"], 2023)  # validates the base file; its own years may vary
    tz_hours = meta["timezone"]
    measured, times = read_measured(config["measured_csv"], config["clock"])
    # Local standard time of the base EPW, then the instant each value represents.
    lst = times.tz_convert("UTC").tz_localize(None) + pd.Timedelta(hours=tz_hours)
    offset = CONVENTIONS[config["timestamp_convention"]] + config["time_shift_min"]
    instants = lst + pd.Timedelta(minutes=offset)
    if ((instants.minute != 30) | (instants.second != 0)).any():
        first = int(np.flatnonzero((instants.minute != 30) | (instants.second != 0))[0])
        raise ValueError(f"row {first + 1}: with timestamp_convention {config['timestamp_convention']!r} and "
                         f"time_shift_min {config['time_shift_min']} the value represents "
                         f"{instants[first]:%Y-%m-%d %H:%M} LST, not an hour centre (HH:30); adjust time_shift_min")
    in_year = instants.year == year
    leap_day = in_year & (instants.month == 2) & (instants.day == 29)
    keep = in_year & ~leap_day
    starts = instants[keep] - pd.Timedelta(minutes=30)
    if starts.duplicated().any():
        raise ValueError(f"duplicate hour {starts[starts.duplicated()][0]:%Y-%m-%d %H:%M} LST in the measured data")
    hours = pd.date_range(f"{year}-01-01 00:00", f"{year}-12-31 23:00", freq="h")
    hours = hours[~((hours.month == 2) & (hours.day == 29))]
    frame = measured[keep].set_axis(starts).reindex(hours)
    report_gaps, filled = {}, {}
    for column in frame.columns:
        filled[column], report_gaps[column] = _fill_gaps(frame[column].to_numpy(dtype=float), config["max_gap_hours"],
                                                         column, hours)
    # The engines read the EPW with a non-leap calendar year and place the sun at the hour centre;
    # solar_position depends on the day of the year only, so any non-leap year gives the same sun.
    centres = pd.date_range("2023-01-01 00:30", periods=8760, freq="h")
    elevation = elevation_at(centres, meta["latitude"], meta["longitude"], tz_hours)
    irradiance = dict(config["irradiance"])
    if "dni_Wm2" in filled:
        irradiance.update(source="measured direct normal and diffuse horizontal")
        dni, dhi = filled["dni_Wm2"], filled["dhi_Wm2"]
        measured_components = True
    else:
        dni, dhi, counts = split_global(filled["ghi_Wm2"], elevation, centres.dayofyear, irradiance["split_model"],
                                        irradiance["min_sun_elevation_deg"], irradiance["max_clearness_index"])
        irradiance.update(source=f"split of global horizontal ({irradiance['split_model']})", **counts)
        measured_components = False
    # Timing diagnostic: each convention moves the instant the values represent.
    chosen = config["timestamp_convention"]
    conventions = {name: timing_metrics(centres + pd.Timedelta(minutes=minutes - CONVENTIONS[chosen]),
                                        filled["ghi_Wm2"], dni if measured_components else None,
                                        dhi if measured_components else None,
                                        meta["latitude"], meta["longitude"], tz_hours)
                   for name, minutes in CONVENTIONS.items()}
    score = closure_score if measured_components else centroid_score
    recommended = min(conventions, key=lambda name: score(conventions[name]))
    # EPW lines: header from the base file, with comment and data-period lines stating the source.
    header = list(base_lines[:8])
    if not header[6].upper().startswith("COMMENTS 2"):
        raise ValueError(f"{config['base_epw'].name}: line 7 must be COMMENTS 2")
    header[6] = (f"COMMENTS 2,Measured year {year} from {config['measured_csv'].name} by dt-weather-from-measured "
                 f"{__version__}; fields not measured copied from {config['base_epw'].name}")
    period = header[7].split(",")
    if period[0].upper() != "DATA PERIODS" or len(period) < 7:
        raise ValueError(f"{config['base_epw'].name}: line 8 must be DATA PERIODS")
    period[4] = calendar.day_name[datetime(year, 1, 1).weekday()]
    header[7] = ",".join(period)
    columns = dict(filled)
    columns["dni_Wm2"], columns["dhi_Wm2"] = dni, dhi
    columns["dew_point_C"] = dew_point(filled["temperature_C"], filled["relative_humidity_pct"])
    lines = list(header)
    for row, text in enumerate(base_lines[8:8 + 8760]):
        fields = text.split(",")
        fields[0] = str(year)
        for name, position in WRITTEN.items():
            if name in columns:
                fields[position] = _text(columns[name][row])
        lines.append(",".join(fields))
    copied = [name for position, name in enumerate(EPW_FIELDS)
              if position >= 5 and position not in {WRITTEN[c] for c in columns if c in WRITTEN}]
    report = dict(
        schema_version=SCHEMA_VERSION, tool="dt-weather-from-measured", version=__version__,
        description=config["description"], year=year,
        inputs={str(config["measured_csv"]): _sha256(config["measured_csv"]),
                str(config["base_epw"]): _sha256(config["base_epw"])},
        location=meta, clock=config["clock"], timestamp_convention=chosen, time_shift_min=config["time_shift_min"],
        rows_read=int(len(measured)), rows_outside_year=int((~in_year).sum()), leap_day_rows_dropped=int(leap_day.sum()),
        max_gap_hours=config["max_gap_hours"], gaps=report_gaps, irradiance=irradiance,
        dew_point="derived from temperature_C and relative_humidity_pct (saturation pressure of preprocessing/weather.py)",
        pressure=("measured" if "pressure_Pa" in measured else f"copied from {config['base_epw'].name}"),
        fields_copied_from_base_epw=copied,
        timing_diagnostic=dict(basis="closure" if measured_components else "global centroid",
                               conventions=conventions, chosen=chosen, recommended=recommended,
                               note="the conversion uses the chosen convention; it never switches by itself"))
    return lines, report


def write_weather(config_path: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    config = load_config(config_path)
    lines, report = convert(config)
    output.mkdir(parents=True)
    epw = output / EPW_NAME
    epw.write_text("\n".join(lines) + "\n", encoding="latin-1")
    read_epw(epw, config["year"] if not calendar.isleap(config["year"]) else 2023)  # the engines can read it
    report["output"] = {str(epw): _sha256(epw)}
    (output / REPORT).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    manifest = dict(schema_version=SCHEMA_VERSION, status="complete", tool="dt-weather-from-measured",
                    version=__version__, timestamp_utc=datetime.now(timezone.utc).isoformat(), command=command,
                    config=str(config["path"]), config_sha256=_sha256(config["path"]),
                    input_hashes=report["inputs"], output_hashes={EPW_NAME: _sha256(epw), REPORT: _sha256(output / REPORT)})
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


def _print_diagnostic(conventions: dict, chosen: str | None, recommended: str | None, basis: str) -> None:
    print(f"Solar timing diagnostic ({basis}):")
    for name, item in conventions.items():
        closure = ("" if item["closure_morning"] is None else
                   f"closure morning {item['closure_morning']:.3f}, afternoon {item['closure_afternoon']:.3f}; ")
        centroid = item["centroid_minus_solar_noon_min"]
        mark = " (chosen)" if name == chosen else ""
        print(f"  {name}{mark}: {closure}global centroid {centroid:+.1f} min from solar noon")
    if recommended is not None:
        print(f"  recommended: {recommended}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measured hourly weather CSV to an EPW for the engines")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--config", type=Path, help="Measured-weather configuration JSON (schema 1.0)")
    group.add_argument("--diagnose", type=Path, help="Print the solar timing diagnostic of an EPW")
    parser.add_argument("--output", type=Path, help="New output directory (with --config) or report JSON (with --diagnose)")
    args = parser.parse_args(argv)
    if args.diagnose:
        result = diagnose_epw(args.diagnose)
        _print_diagnostic({f"shift {k} min": v for k, v in result["shifts_min"].items()}, "shift 0 min", None,
                          "closure and centroid")
        print(f"  best shift by closure: {result['best_shift_by_closure_min']} min")
        if args.output:
            if args.output.exists():
                raise FileExistsError(f"Refusing to overwrite {args.output}")
            args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return 0
    if not args.output:
        parser.error("--output is required with --config")
    command = list(sys.argv) if argv is None else ["dt-weather-from-measured", *argv]
    out = write_weather(args.config, args.output, command)
    report = json.loads((out / REPORT).read_text(encoding="utf-8"))
    diagnostic = report["timing_diagnostic"]
    _print_diagnostic(diagnostic["conventions"], diagnostic["chosen"], diagnostic["recommended"], diagnostic["basis"])
    print(f"Weather written: {out / EPW_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
