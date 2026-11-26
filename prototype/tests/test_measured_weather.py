"""WP10: measured-year weather CSV to EPW, the Erbs split and the solar timing diagnostic."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.preprocessing import measured_weather as mw
from dt_prototype.common.preprocessing.weather import read_epw
from dt_prototype.Energy_carriers.cli import main as energy_main
from scripts.compare_runs import compare_runs

ROOT = Path(__file__).resolve().parents[1]
VENICE = ROOT / "data" / "examples" / "ITA_Venezia-Tessera.161050_IGDG.epw"
PROJECT = ROOT / "configs" / "example.json"
ENERGY = ROOT / "configs" / "energy_example.json"
CLOCK = {"convention": "standard", "timezone": "Etc/GMT-1"}
ENGINE_COLUMNS = ("temp_air", "relative_humidity", "pressure", "ghi", "dni", "dhi", "wind_direction", "wind_speed",
                  "opaque_sky_cover")


@pytest.fixture(scope="module")
def venice_csv():
    return mw.epw_to_measured(VENICE, 2023)


def convert(folder: Path, frame: pd.DataFrame, name="run", **config) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    frame.to_csv(folder / f"{name}.csv", index=False)
    data = dict(schema_version="1.0", measured_csv=f"{name}.csv", base_epw=str(VENICE), year=2023, clock=CLOCK,
                max_gap_hours=0)
    data.update(config)
    (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    return mw.write_weather(folder / f"{name}.json", folder / f"{name}_out")


def epw_rows(path: Path) -> list[list[str]]:
    return [line.split(",") for line in path.read_text(encoding="latin-1").splitlines()[8:]]


def report(out: Path) -> dict:
    return json.loads((out / mw.REPORT).read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------------- #
# Round trip and calendar
# ------------------------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def round_trip(tmp_path_factory, venice_csv):
    folder = tmp_path_factory.mktemp("round_trip")
    return convert(folder, venice_csv)


def test_round_trip_reproduces_every_field_the_engines_read(round_trip):
    original, _ = read_epw(VENICE)
    rebuilt, meta = read_epw(round_trip / mw.EPW_NAME)
    for column in ENGINE_COLUMNS:
        np.testing.assert_array_equal(rebuilt[column].to_numpy(), original[column].to_numpy(), err_msg=column)
    assert meta == read_epw(VENICE)[1]
    info = report(round_trip)
    assert info["irradiance"]["source"].startswith("measured")
    assert info["pressure"] == "measured" and info["rows_outside_year"] == 0
    assert "wind_direction_deg" in info["fields_copied_from_base_epw"]
    assert "dry_bulb_C" not in info["fields_copied_from_base_epw"]
    manifest = json.loads((round_trip / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete"


def test_round_trip_reproduces_the_energy_run_exactly(tmp_path, round_trip):
    project = json.loads(PROJECT.read_text(encoding="utf-8"))
    for key in ("geometry", "envelopes", "schedules", "systems", "weather_epw"):
        project["inputs"][key] = str((PROJECT.parent / project["inputs"][key]).resolve())
    project["inputs"]["weather_epw"] = str(round_trip / mw.EPW_NAME)
    (tmp_path / "project.json").write_text(json.dumps(project), encoding="utf-8")
    common = ["--energy-config", str(ENERGY), "--engine", "Monthly_SS", "--diagnostics", "core"]
    energy_main(["--config", str(PROJECT), *common, "--output", str(tmp_path / "original")])
    energy_main(["--config", str(tmp_path / "project.json"), *common, "--output", str(tmp_path / "measured")])
    result = compare_runs(tmp_path / "original", tmp_path / "measured")
    assert result["status"] == "identical", result["differing_tables"]
    assert result["tables_compared"] > 0


def test_leap_year_drops_29_february_and_keeps_the_other_hours(tmp_path, venice_csv, round_trip):
    hours = pd.date_range("2024-01-01 01:00", periods=8784, freq="h")
    leap = (hours - pd.Timedelta(hours=1)).strftime("%m-%d") == "02-29"
    frame = pd.DataFrame({"time": [f"{t:%Y-%m-%dT%H:%M:%S}+01:00" for t in hours]})
    for column in venice_csv.columns[1:]:
        values = np.full(len(hours), 1.0)
        values[~leap] = venice_csv[column].to_numpy()
        frame[column] = values
    frame.loc[leap, "pressure_Pa"] = 101325.0
    out = convert(tmp_path, frame, year=2024)
    info = report(out)
    assert info["leap_day_rows_dropped"] == 24 and info["year"] == 2024
    leap_rows, plain_rows = epw_rows(out / mw.EPW_NAME), epw_rows(round_trip / mw.EPW_NAME)
    assert len(leap_rows) == 8760
    assert all(row[0] == "2024" for row in leap_rows)
    assert [row[1:] for row in leap_rows] == [row[1:] for row in plain_rows]
    header = (out / mw.EPW_NAME).read_text(encoding="latin-1").splitlines()
    assert header[7].split(",")[4] == "Monday"  # 1 January 2024
    assert "Measured year 2024" in header[6]


def test_rows_outside_the_year_are_left_out_and_counted(tmp_path, venice_csv):
    extra = venice_csv.iloc[[0]].assign(time="2024-01-01T01:00:00+01:00")
    before = venice_csv.iloc[[0]].assign(time="2023-01-01T00:00:00+01:00")  # hour ending 00:00 belongs to 2022
    out = convert(tmp_path, pd.concat([before, venice_csv, extra], ignore_index=True))
    assert report(out)["rows_outside_year"] == 2


def test_short_gaps_are_filled_linearly_and_counted(tmp_path, venice_csv):
    frame = venice_csv.copy()
    frame["temperature_C"] = frame["temperature_C"].astype(object)
    frame.loc[[4000, 4001, 4002], "temperature_C"] = ""
    frame = frame.drop(index=[5000, 5001])  # two missing rows
    out = convert(tmp_path, frame, max_gap_hours=3)
    info = report(out)
    assert info["gaps"]["temperature_C"] == {"hours_filled": 5, "longest_gap_h": 3}
    assert info["gaps"]["ghi_Wm2"] == {"hours_filled": 2, "longest_gap_h": 2}
    rebuilt, _ = read_epw(out / mw.EPW_NAME)
    t = venice_csv["temperature_C"].to_numpy()
    expected = t[3999] + (t[4003] - t[3999]) * np.array([1, 2, 3]) / 4
    np.testing.assert_allclose(rebuilt.temp_air.to_numpy()[4000:4003], expected, rtol=0, atol=1e-12)


@pytest.mark.parametrize("change, message", [
    (lambda f: f.drop(index=range(4000, 4004)), "gap of 4 h"),
    (lambda f: f.drop(index=[0]), "start of the year"),
    (lambda f: f.drop(index=[8759]), "end of the year"),
])
def test_long_gaps_and_gaps_at_the_ends_stop_the_conversion(tmp_path, venice_csv, change, message):
    with pytest.raises(ValueError, match=message):
        convert(tmp_path, change(venice_csv.copy()), max_gap_hours=3)
    assert not (tmp_path / "run_out").exists()


# ------------------------------------------------------------------------------------------- #
# Time conventions
# ------------------------------------------------------------------------------------------- #
def _shift(frame: pd.DataFrame, hours: int) -> pd.DataFrame:
    times = pd.to_datetime(frame.time) + pd.Timedelta(hours=hours)
    return frame.assign(time=[t.isoformat() for t in times])


def test_interval_start_stamps_give_the_same_file(tmp_path, venice_csv, round_trip):
    out = convert(tmp_path, _shift(venice_csv, -1), timestamp_convention="interval_start")
    assert epw_rows(out / mw.EPW_NAME) == epw_rows(round_trip / mw.EPW_NAME)


def test_instantaneous_on_the_hour_needs_an_explicit_shift(tmp_path, venice_csv, round_trip):
    with pytest.raises(ValueError, match="not an hour centre"):
        convert(tmp_path, venice_csv, name="a", timestamp_convention="instantaneous")
    out = convert(tmp_path, venice_csv, name="b", timestamp_convention="instantaneous", time_shift_min=-30)
    assert epw_rows(out / mw.EPW_NAME) == epw_rows(round_trip / mw.EPW_NAME)


def test_naive_civil_times_are_read_in_the_clock_zone(tmp_path, venice_csv, round_trip):
    naive = venice_csv.assign(time=[t[:19] for t in venice_csv.time])
    out = convert(tmp_path, naive, name="naive")  # standard clock Etc/GMT-1 = the file's offset
    assert epw_rows(out / mw.EPW_NAME) == epw_rows(round_trip / mw.EPW_NAME)
    with pytest.raises(Exception, match="(?i)ambiguous|nonexistent|exist"):
        convert(tmp_path, naive, name="civil", clock={"convention": "civil", "timezone": "Europe/Rome"})


def test_duplicate_hours_are_refused(tmp_path, venice_csv):
    with pytest.raises(ValueError, match="duplicate hour"):
        convert(tmp_path, pd.concat([venice_csv, venice_csv.iloc[[100]]], ignore_index=True))


@pytest.mark.parametrize("change, message", [
    (lambda f: f.assign(extra=1), "unknown columns"),
    (lambda f: f.drop(columns=["dhi_Wm2"]), "both dni_Wm2 and dhi_Wm2"),
    (lambda f: f.drop(columns=["wind_speed_m_s"]), "missing columns"),
    (lambda f: f.assign(ghi_Wm2=f.ghi_Wm2.astype(object).where(f.index != 10, "n/a")), "not a number"),
    (lambda f: f.assign(ghi_Wm2=f.ghi_Wm2.where(f.index != 10, -3.0)), "outside"),
    (lambda f: f.assign(relative_humidity_pct=f.relative_humidity_pct.where(f.index != 10, 0.0)), "above 0"),
])
def test_measured_csv_is_read_strictly(tmp_path, venice_csv, change, message):
    with pytest.raises(ValueError, match=message):
        convert(tmp_path, change(venice_csv.copy()))


@pytest.mark.parametrize("change, message", [
    (dict(colour="red"), "unknown fields"),
    (dict(schema_version="2.0"), "schema_version"),
    (dict(timestamp_convention="middle"), "timestamp_convention"),
    (dict(time_shift_min=7.5), "whole number"),
    (dict(max_gap_hours=-1), "max_gap_hours"),
    (dict(irradiance={"split_model": "perez"}), "split_model"),
    (dict(irradiance={"min_sun_elevation_deg": 0.5}), "min_sun_elevation_deg"),
    (dict(irradiance={"albedo": 0.2}), "allowed fields"),
    (dict(year=2023.5), "whole number"),
    (dict(clock={"convention": "standard", "timezone": "Europe/Rome"}), "fixed-offset"),
])
def test_configuration_is_strict(tmp_path, venice_csv, change, message):
    with pytest.raises(ValueError, match=message):
        convert(tmp_path, venice_csv, **change)


def test_missing_gap_policy_is_refused(tmp_path, venice_csv):
    venice_csv.to_csv(tmp_path / "m.csv", index=False)
    (tmp_path / "c.json").write_text(json.dumps(dict(schema_version="1.0", measured_csv="m.csv", base_epw=str(VENICE),
                                                     year=2023, clock=CLOCK)), encoding="utf-8")
    with pytest.raises(ValueError, match="max_gap_hours"):
        mw.load_config(tmp_path / "c.json")


# ------------------------------------------------------------------------------------------- #
# Erbs split
# ------------------------------------------------------------------------------------------- #
@pytest.mark.parametrize("kt, expected", [
    (0.10, 0.991),       # k_t <= 0.22: 1 - 0.09 k_t
    (0.22, 0.9802),
    (0.50, 0.65915),     # 0.9511 - 0.1604 k + 4.388 k2 - 16.638 k3 + 12.336 k4
    (0.80, 0.1652696),
    (0.90, 0.165),       # k_t > 0.80
])
def test_erbs_correlation_against_hand_values(kt, expected):
    assert float(mw.erbs_diffuse_fraction(kt)) == pytest.approx(expected, abs=1e-12)


def test_extraterrestrial_normal_irradiance_against_hand_value():
    # 1 January: 1367 x (1.000110 + 0.034221 + 0.000719)
    assert float(mw.extraterrestrial_normal(1)) == pytest.approx(1414.91335, abs=1e-9)


@pytest.fixture(scope="module")
def venice_split():
    df, meta = read_epw(VENICE)
    centres = pd.date_range("2023-01-01 00:30", periods=8760, freq="h")
    elevation = mw.elevation_at(centres, meta["latitude"], meta["longitude"], meta["timezone"])
    dni, dhi, counts = mw.split_global(df.ghi, elevation, centres.dayofyear)
    return df, elevation, centres, dni, dhi, counts


def test_split_conserves_global_irradiance_at_every_hour(venice_split):
    df, elevation, centres, dni, dhi, counts = venice_split
    horizontal = dni * np.sin(np.radians(elevation)) + dhi
    up = elevation >= 5.0
    np.testing.assert_allclose(horizontal[up], df.ghi.to_numpy()[up], rtol=0, atol=1e-9)
    np.testing.assert_array_equal(dhi[~up], df.ghi.to_numpy()[~up])
    assert (dni[~up] == 0).all() and (dni >= 0).all() and (dhi >= 0).all()
    assert (dni <= mw.extraterrestrial_normal(centres.dayofyear) + 1e-9).all()
    assert counts["hours_below_min_elevation_with_global"] == int(((~up) & (df.ghi.to_numpy() > 0)).sum())


def test_capped_direct_keeps_the_balance():
    ghi, elevation, day = np.array([900.0, 300.0]), np.array([30.0, 30.0]), np.array([172, 172])
    dni, dhi, counts = mw.split_global(ghi, elevation, day, max_clearness_index=1.2)
    g_on = mw.extraterrestrial_normal(day)
    assert counts["hours_clearness_above_max"] == 1 and counts["hours_direct_capped"] == 1
    assert dni[0] == pytest.approx(g_on[0])
    np.testing.assert_allclose(dni * 0.5 + dhi, ghi, rtol=0, atol=1e-9)


def test_split_is_used_when_components_are_absent(tmp_path, venice_csv):
    out = convert(tmp_path, venice_csv.drop(columns=["dni_Wm2", "dhi_Wm2"]))
    info = report(out)
    assert info["irradiance"]["source"] == "split of global horizontal (erbs)"
    assert info["irradiance"]["min_sun_elevation_deg"] == 5.0
    rebuilt, meta = read_epw(out / mw.EPW_NAME)
    centres = pd.date_range("2023-01-01 00:30", periods=8760, freq="h")
    elevation = mw.elevation_at(centres, meta["latitude"], meta["longitude"], meta["timezone"])
    up = elevation >= 5.0
    horizontal = rebuilt.dni * np.sin(np.radians(elevation)) + rebuilt.dhi
    np.testing.assert_allclose(horizontal[up], rebuilt.ghi[up], rtol=0, atol=1e-6)


# ------------------------------------------------------------------------------------------- #
# Timing diagnostic
# ------------------------------------------------------------------------------------------- #
def test_diagnostic_of_the_venice_file_matches_the_planning_check():
    result = mw.diagnose_epw(VENICE)
    zero = result["shifts_min"]["0"]
    assert zero["closure_morning"] < 0.98 and zero["closure_afternoon"] > 1.02
    assert result["best_shift_by_closure_min"] == 30
    assert abs(zero["centroid_minus_solar_noon_min"]) < 10.0  # global irradiance is centred on solar noon


@pytest.mark.bestest
def test_diagnostic_of_the_drycold_file_matches_the_planning_check(drycold):
    result = mw.diagnose_epw(drycold)
    zero = result["shifts_min"]["0"]
    assert zero["closure_morning"] > 1.05 and zero["closure_afternoon"] < 0.95
    assert result["best_shift_by_closure_min"] == -30


def test_conversion_recommends_but_does_not_switch_the_convention(tmp_path, venice_csv, round_trip):
    ghi_only = venice_csv.drop(columns=["dni_Wm2", "dhi_Wm2"])
    first = ghi_only.iloc[[-1]].assign(time="2023-01-01T00:00:00+01:00")  # the stamp interval_start needs first
    frame = pd.concat([first, ghi_only], ignore_index=True)
    out = convert(tmp_path, frame, timestamp_convention="interval_start")
    diagnostic = report(out)["timing_diagnostic"]
    assert diagnostic["basis"] == "global centroid"
    assert diagnostic["chosen"] == "interval_start" and diagnostic["recommended"] == "interval_end"
    centroids = {name: item["centroid_minus_solar_noon_min"] for name, item in diagnostic["conventions"].items()}
    assert centroids["interval_start"] - centroids["interval_end"] == pytest.approx(60.0, abs=0.5)
    rebuilt, _ = read_epw(out / mw.EPW_NAME)
    original, _ = read_epw(VENICE)
    # The chosen convention is applied: every value lands one hour later than in the source file.
    np.testing.assert_array_equal(rebuilt.ghi.to_numpy()[1:], original.ghi.to_numpy()[:-1])


def test_command_line_diagnose_and_convert(tmp_path, venice_csv, capsys):
    assert mw.main(["--diagnose", str(VENICE), "--output", str(tmp_path / "d.json")]) == 0
    assert "best shift by closure: 30 min" in capsys.readouterr().out
    assert json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))["best_shift_by_closure_min"] == 30
    with pytest.raises(FileExistsError):
        mw.main(["--diagnose", str(VENICE), "--output", str(tmp_path / "d.json")])
    venice_csv.to_csv(tmp_path / "m.csv", index=False)
    (tmp_path / "c.json").write_text(json.dumps(dict(schema_version="1.0", measured_csv="m.csv", base_epw=str(VENICE),
                                                     year=2023, clock=CLOCK, max_gap_hours=0)), encoding="utf-8")
    assert mw.main(["--config", str(tmp_path / "c.json"), "--output", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "recommended:" in printed and "(chosen)" in printed
    with pytest.raises(FileExistsError):
        mw.write_weather(tmp_path / "c.json", tmp_path / "out")
