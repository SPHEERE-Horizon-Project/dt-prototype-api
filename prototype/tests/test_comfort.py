"""WP5: ISO 7730 PMV kernel, comfort settings, simulated and sensor comfort KPIs."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.building_facts import FACT_COLUMNS
from dt_prototype.common.output_paths import output_component
from dt_prototype.postprocessing.comfort import Comfort, heating_days, occupied_mask, parse_comfort
from dt_prototype.postprocessing.comfort_pmv import pmv_ppd, vapour_pressure
from dt_prototype.postprocessing.engine import calculate

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
FIXTURE = ROOT / "tests" / "fixtures" / "pmv_reference.csv"
EPW = ROOT / "data" / "examples" / "ITA_Venezia-Tessera.161050_IGDG.epw"
TIMES = pd.date_range("2023-01-01", "2024-01-01", freq="h", inclusive="left")
COMFORT = dict(enabled=True, met=1.2, clo={"heating_season": 1.0, "cooling_season": 0.5}, air_speed_m_s=0.1,
               occupied={"weekday": [8, 18], "weekend": None}, pmv_band=[-0.3, 0.3], overheating_threshold_C=26,
               heating_season=[288, 120], contract_band_C=[20, 26])


# --- kernel ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def reference():
    frame = pd.read_csv(FIXTURE, comment="#")
    assert open(FIXTURE, encoding="utf-8").readline().startswith("# pythermalcomfort 4.8.1")
    return frame


def test_kernel_matches_the_library_grid(reference):
    grid = reference[reference.source == "grid"]
    assert len(grid) == 2000
    pmv, ppd, valid = pmv_ppd(grid.ta, grid.tr, grid.vel, grid.rh, grid.met, grid.clo)
    assert np.abs(pmv - grid.pmv).max() <= 0.01
    assert np.abs(ppd - grid.ppd).max() <= 0.5
    # Validity agrees except on the edge of a limit, where the vapour-pressure formulas differ slightly.
    edge = (np.abs(np.abs(grid.pmv) - 2) < 0.01) | (np.abs(vapour_pressure(grid.ta, grid.rh) - 2700) < 30)
    assert valid[~edge.to_numpy()].all()


def test_kernel_matches_the_library_published_cases(reference):
    cases = reference[reference.source.str.startswith(("library_doc", "library_test"))]
    assert len(cases) == 4
    pmv, ppd, valid = pmv_ppd(cases.ta, cases.tr, cases.vel, cases.rh, cases.met, cases.clo)
    assert valid.all()
    assert np.abs(pmv - cases.pmv).max() <= 0.01 and np.abs(ppd - cases.ppd).max() <= 0.5
    published = cases.published_pmv.to_numpy(float)
    assert np.abs(np.round(pmv, 2) - np.round(published, 2)).max() <= 0.01
    # ISO 7730 Annex D formula as published in the library test (-0.13201636).
    assert pmv_ppd(25, 25, 0.1, 50, 1.1, 0.5)[0] == pytest.approx(-0.13201636, abs=1e-6)


def test_inputs_outside_the_iso_ranges_are_flagged(reference):
    limits = reference[reference.source.str.startswith("limit")]
    assert (limits.library_valid == 0).all() and len(limits) == 7
    _, _, valid = pmv_ppd(limits.ta, limits.tr, limits.vel, limits.rh, limits.met, limits.clo)
    assert not valid.any()
    for args in [(9.9, 20, 0.1, 50, 1.2, 0.5), (20, 40.1, 0.1, 50, 1.2, 0.5), (20, 20, 1.1, 50, 1.2, 0.5),
                 (20, 20, 0.1, 50, 0.79, 0.5), (20, 20, 0.1, 50, 1.2, 2.01)]:
        pmv, _, valid = pmv_ppd(*args)
        assert not valid and np.isfinite(pmv)
    assert pmv_ppd(20, 20, 0.1, 50, 1.2, 0.5)[2]
    pmv, ppd, valid = pmv_ppd(np.nan, 20, 0.1, 50, 1.2, 0.5)
    assert math.isnan(pmv) and not valid
    with pytest.raises(ValueError):
        pmv_ppd(20, 20, -0.1, 50, 1.2, 0.5)


# --- settings and calendar -----------------------------------------------------------

def test_comfort_settings(tmp_path):
    assert parse_comfort({"enabled": False}, tmp_path) == Comfort(False)
    parsed = parse_comfort(COMFORT, tmp_path)
    assert parsed.enabled and parsed.weekday == (8.0, 18.0) and parsed.weekend is None
    for change, message in [({"met": 5}, "met"), ({"pmv_band": [0.3, -0.3]}, "pmv_band"),
                            ({"occupied": {"weekday": [18, 8], "weekend": None}}, "occupied"),
                            ({"heating_season": [0, 120]}, "heating_season"), ({"colour": 1}, "unknown"),
                            ({"weather_epw": "missing.epw"}, "not found")]:
        with pytest.raises(ValueError, match=message):
            parse_comfort({**COMFORT, **change}, tmp_path)
    with pytest.raises(ValueError, match="missing"):
        parse_comfort({"enabled": True}, tmp_path)


def test_occupancy_and_heating_season_calendar():
    comfort = parse_comfort(COMFORT, Path("."))
    mask = occupied_mask(TIMES, comfort)
    assert mask.sum() == 260 * 10  # 2023 has 260 weekdays; 08:00-18:00
    assert not mask[TIMES == pd.Timestamp("2023-01-02 07:00")].any() and mask[TIMES == pd.Timestamp("2023-01-02 08:00")].all()
    assert not mask[TIMES == pd.Timestamp("2023-01-07 10:00")].any()  # Saturday
    heating = heating_days(TIMES, (288, 120))
    assert heating[TIMES == pd.Timestamp("2023-01-15 12:00")].all()
    assert not heating[TIMES == pd.Timestamp("2023-07-15 12:00")].any()
    assert heating[TIMES == pd.Timestamp("2023-12-31 12:00")].all()


# --- engine: synthetic Dynamic_RC run and sensors ---------------------------------------

def _series(seed=0):
    rng = np.random.default_rng(seed)
    hours = np.arange(len(TIMES))
    ta = 22 + 3 * np.sin(2 * np.pi * hours / 24) + rng.normal(0, 0.5, len(TIMES))
    tr = ta - 1.0
    rh = 0.5 + 0.1 * np.sin(2 * np.pi * hours / 8760)
    return ta, tr, rh


def write_dynamic_run(folder: Path, weather_hash: str):
    folder.mkdir(parents=True)
    months = [f"2023-{m:02d}" for m in range(1, 13)]
    common = dict(model="Dynamic_RC 5R1C", representation="sum_of_independent_zones", resolution="dynamic")
    pd.DataFrame([dict(period_id=m, total_imported_carrier_kWh=1.0, building_id="A", building_name="A", **common)
                  for m in months]).to_csv(folder / "energy_monthly.csv", index=False)
    pd.DataFrame([dict(period_id=m, service="zone_heating", technology="t", carrier="electricity",
                       generator_output_kWh=1.0, delivered_kWh=1.0, building_id="A", building_name="A", **common)
                  for m in months]).to_csv(folder / "service_monthly.csv", index=False)
    manifest = dict(status="complete", thermal_boundary="b", excluded_services=[],
                    input_hashes={"geometry": "g", "weather_epw": weather_hash},
                    configuration={"inputs": {"calendar_year": 2023, "time_steps_per_hour": 1,
                                              "azimuth_subdivisions": 8}},
                    cases=[dict(building_id="A", model="Dynamic_RC 5R1C", representation="sum_of_independent_zones",
                                currency="EUR")], buildings=[dict(building_id="A", pv_capacity_kWp=0.0)])
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    case = folder / "cases" / output_component("A") / output_component("Dynamic_RC_5R1C")
    case.mkdir(parents=True)
    columns = {}
    for zone, seed in (("upper", 1), ("lower", 2)):
        ta, tr, rh = _series(seed)
        columns.update({f"zone_{zone}_air_temperature": ta, f"zone_{zone}_mean_radiant_temperature": tr,
                        f"zone_{zone}_operative_temperature": (ta + tr) / 2, f"zone_{zone}_relative_humidity": rh})
    frame = pd.DataFrame(columns, index=pd.Index(TIMES, name="time"))
    frame.insert(0, "air_temperature", 0.0)
    frame.to_csv(case / "thermal_dynamic.csv")
    return frame


def write_facts(folder: Path, areas=(100.0, 300.0)):
    folder.mkdir(parents=True)
    rows = [("A", "", "net_conditioned_area_m2", sum(areas)), ("A", "upper", "net_conditioned_area_m2", areas[0]),
            ("A", "lower", "net_conditioned_area_m2", areas[1])]
    pd.DataFrame([dict(building_id=b, zone_id=z, fact_id=f, value=v, unit="m2", source="t") for b, z, f, v in rows],
                 columns=list(FACT_COLUMNS)).to_csv(folder / "building_facts.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps(dict(status="complete", tool="dt-building-facts",
                                                          input_hashes={"geometry": "g"})), encoding="utf-8")


def write_sensors(folder: Path, frame: pd.DataFrame, *, drop=0, radiant=True, offset=False,
                  timezone="Etc/GMT-1"):
    """Sensor files holding the zone series of a thermal_dynamic frame (standard time UTC+1 by default)."""
    folder.mkdir(parents=True)
    rows = []
    for zone in ("upper", "lower"):
        quantities = [("air_temperature_C", "C", f"zone_{zone}_air_temperature", 1.0),
                      ("relative_humidity_pct", "%", f"zone_{zone}_relative_humidity", 100.0)]
        if radiant:
            quantities.append(("mean_radiant_temperature_C", "C", f"zone_{zone}_mean_radiant_temperature", 1.0))
        for quantity, unit, column, scale in quantities:
            series_id = f"{zone}_{quantity}"
            times = frame.index.strftime("%Y-%m-%dT%H:%M:%S")
            if offset:  # the same instants written in UTC with an offset
                times = frame.index.tz_localize("Etc/GMT-1").tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S%z")
            data = pd.DataFrame(dict(time=times, value=frame[column].to_numpy() * scale, quality="ok"))
            if drop:
                data.loc[data.index[:drop], "quality"] = "missing"
            data.to_csv(folder / f"{series_id}.csv", index=False)
            rows.append(dict(series_id=series_id, building_id="A", zone_id=zone, quantity=quantity, unit=unit,
                             timezone=timezone, file=f"{series_id}.csv"))
    pd.DataFrame(rows).to_csv(folder / "sensors.csv", index=False)


def write_settings(folder: Path, comfort=COMFORT, sensors=True, weather=None):
    data = dict(schema_version="1.0", settings_id="comfort", catalogue=str(CATALOGUE), select=["IEQ1", "IEQ2",
                                                                                             "IEQ4", "IEQ7"],
                area_basis="net_conditioned_area_m2",
                sources=dict(facts=str(folder / "facts" / "building_facts.csv"),
                             energy_runs=[dict(run_id="sim", scenario_id="baseline", results=str(folder / "run"),
                                               model="Dynamic_RC 5R1C",
                                               representations=["sum_of_independent_zones"])],
                             sensors=str(folder / "sensors" / "sensors.csv") if sensors else None),
                comfort={**comfort, **({"weather_epw": str(weather)} if weather else {})})
    path = folder / "settings.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture()
def case(tmp_path):
    weather = hashlib.sha256(EPW.read_bytes()).hexdigest()
    frame = write_dynamic_run(tmp_path / "run", weather)
    write_facts(tmp_path / "facts")
    write_sensors(tmp_path / "sensors", frame)
    return tmp_path, frame


def one(kpis, kpi_id, variant, scope, zone_id=""):
    rows = kpis[(kpis.kpi_id == kpi_id) & (kpis.variant == variant) & (kpis.scope == scope)
                & (kpis.zone_id == zone_id)]
    assert len(rows) == 1, (kpi_id, variant, scope, zone_id, len(rows))
    return rows.iloc[0]


def test_simulated_and_sensor_paths_agree_on_identical_series(case):
    folder, frame = case
    _, _, kpis, coverage, _ = calculate(write_settings(folder))
    for zone in ("upper", "lower"):
        sim = one(kpis, "IEQ1", "pmv_hours", "zone", zone)
        sensor = one(kpis, "IEQ1", "pmv_hours_sensor", "zone", zone)
        assert float(sim.value) == float(sensor.value) and sim.status == sensor.status
        # Some cold hours have PMV < -2, outside the ISO 7730 range: not evaluated on either path.
        assert float(sim.coverage) == float(sensor.coverage) < 1
        assert float(one(kpis, "IEQ4", "hours_above_threshold", "zone", zone).value) == float(
            one(kpis, "IEQ4", "hours_above_threshold_sensor", "zone", zone).value)
    assert one(kpis, "IEQ1", "pmv_hours", "building").basis == "simulated"
    assert one(kpis, "IEQ1", "pmv_hours_sensor", "building").basis == "measured"


def test_hand_checked_hours_and_area_weighting(case):
    folder, frame = case
    _, _, kpis, _, _ = calculate(write_settings(folder))
    comfort = parse_comfort(COMFORT, folder)
    occupied = occupied_mask(TIMES, comfort)
    expected = {}
    for zone in ("upper", "lower"):
        top = frame[f"zone_{zone}_operative_temperature"].to_numpy()
        expected[zone] = float((occupied & (top > 26)).sum())
        assert float(one(kpis, "IEQ4", "hours_above_threshold", "zone", zone).value) == expected[zone]
    building = one(kpis, "IEQ4", "hours_above_threshold", "building")
    assert float(building.value) == pytest.approx((100 * expected["upper"] + 300 * expected["lower"]) / 400, rel=1e-12)
    inside = {}
    for zone in ("upper", "lower"):
        top = frame[f"zone_{zone}_operative_temperature"].to_numpy()[occupied]
        inside[zone] = 100 * ((top >= 20) & (top <= 26)).mean()
        assert float(one(kpis, "IEQ7", "contract_fulfilment", "zone", zone).value) == pytest.approx(inside[zone],
                                                                                                    rel=1e-12)
    pmv_row = one(kpis, "IEQ1", "pmv_hours", "zone", "upper")
    ta = frame.zone_upper_air_temperature.to_numpy()
    clo = np.where(heating_days(TIMES, (288, 120)), 1.0, 0.5)
    pmv, _, valid = pmv_ppd(ta, frame.zone_upper_mean_radiant_temperature, 0.1,
                            frame.zone_upper_relative_humidity * 100, 1.2, clo)
    use = occupied & valid
    assert float(pmv_row.value) == float(((pmv[use] < -0.3) | (pmv[use] > 0.3)).sum())
    assert float(pmv_row.coverage) == pytest.approx(use.sum() / occupied.sum(), rel=1e-12)


def test_gaps_lower_coverage_and_missing_radiant_temperature_is_flagged(tmp_path):
    frame = write_dynamic_run(tmp_path / "run", "w")
    write_facts(tmp_path / "facts")
    write_sensors(tmp_path / "sensors", frame, drop=24 * 31, radiant=False)  # January missing
    _, _, kpis, _, _ = calculate(write_settings(tmp_path))
    row = one(kpis, "IEQ1", "pmv_hours_sensor", "zone", "upper")
    january = occupied_mask(TIMES[:24 * 31], parse_comfort(COMFORT, tmp_path)).sum()
    assert float(row.coverage) <= 1 - january / 2600 + 1e-12
    assert "partial_coverage" in row.status and "tr_assumed_equal_ta" in row.status


def test_sensor_time_stamps_with_an_offset_are_converted(tmp_path):
    frame = write_dynamic_run(tmp_path / "run", "w")
    write_facts(tmp_path / "facts")
    write_sensors(tmp_path / "sensors", frame.loc["2023-01-01":"2023-03-01"], offset=True)
    _, _, kpis, _, _ = calculate(write_settings(tmp_path))
    row = one(kpis, "IEQ4", "hours_above_threshold_sensor", "zone", "upper")
    top = frame.loc["2023-01-01":"2023-03-01"]
    occupied = occupied_mask(top.index, parse_comfort(COMFORT, tmp_path))
    expected = (occupied & (top.zone_upper_operative_temperature.to_numpy() > 26)).sum()
    assert float(row.value) == float(expected)


def test_adaptive_exceedance_uses_the_existing_en16798_function(case):
    from dt_prototype.Dynamic_RC.postprocessing.comfort import en16798_category_series
    from dt_prototype.common.preprocessing.weather import process_epw

    folder, frame = case
    _, _, kpis, _, _ = calculate(write_settings(folder, weather=EPW))
    outdoor = process_epw(EPW, year=2023, time_steps_per_hour=1, azimuth_subdivisions=8).df["temp_air"]
    occupied = occupied_mask(TIMES, parse_comfort(COMFORT, folder))
    top = frame.zone_upper_operative_temperature
    categories = en16798_category_series(top, pd.Series(outdoor.to_numpy(), index=top.index)).to_numpy()
    expected = 100 * (categories[occupied] > 2).mean()
    assert float(one(kpis, "IEQ2", "adaptive_exceedance", "zone", "upper").value) == pytest.approx(expected,
                                                                                                    rel=1e-12)


def test_adaptive_exceedance_needs_the_weather_and_comfort_can_be_off(case):
    folder, _ = case
    _, _, _, coverage, _ = calculate(write_settings(folder))
    row = coverage[(coverage.kpi_id == "IEQ2")].iloc[0]
    assert row.outcome == "missing_stream" and "weather_epw" in row.reason
    path = write_settings(folder, comfort={"enabled": False}, sensors=False)
    _, _, kpis, coverage, _ = calculate(path)
    comfort_rows = coverage[coverage.kpi_id.isin(["IEQ1", "IEQ2", "IEQ4", "IEQ7"])]
    assert set(comfort_rows.outcome) == {"not_selected"} and kpis.empty


def test_weather_must_be_the_one_of_the_run(case, tmp_path):
    folder, _ = case
    other = tmp_path / "other.epw"
    other.write_bytes(EPW.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="weather"):
        calculate(write_settings(folder, weather=other))


def test_naive_times_at_a_clock_change_are_refused(tmp_path):
    frame = write_dynamic_run(tmp_path / "run", "w")
    write_facts(tmp_path / "facts")
    write_sensors(tmp_path / "sensors", frame.loc["2023-03-25":"2023-03-27"], timezone="Europe/Rome")
    with pytest.raises(ValueError, match="clock change"):
        calculate(write_settings(tmp_path))
