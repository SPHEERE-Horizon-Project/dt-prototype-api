"""WP13: TM52 overheating (R1) and thermal autonomy (R2) in free-running runs."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.building_facts import FACT_COLUMNS, main as facts_main
from dt_prototype.common.output_paths import output_component
from dt_prototype.Energy_carriers.workflow import run_project
from dt_prototype.Monthly_SS_VBDD import VBOptions
from dt_prototype.postprocessing.catalogue import CATALOGUE_COLUMNS, load_catalogue
from dt_prototype.postprocessing.cli import main as kpi_main
from dt_prototype.postprocessing.comfort import occupied_mask, parse_comfort
from dt_prototype.postprocessing.overheating import FREE_RUNNING, is_free_running, tm52_criteria
from dt_prototype.preparation import load_setup, prepare_setup

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
EPW = ROOT / "data" / "examples" / "ITA_Venezia-Tessera.161050_IGDG.epw"
TIMES = pd.date_range("2023-01-01", "2024-01-01", freq="h", inclusive="left")
OCCUPIED = {"weekday": [8, 18], "weekend": [8, 18]}  # every day 08:00-18:00
COMFORT = dict(enabled=True, met=1.2, clo={"heating_season": 1.0, "cooling_season": 0.5}, air_speed_m_s=0.1,
               occupied=OCCUPIED, pmv_band=[-0.5, 0.5], overheating_threshold_C=26, heating_season=[288, 120])
T_MAX_20 = 0.33 * 20 + 21.8  # 28.4 C with a constant outdoor temperature of 20 C


def occupied():
    return occupied_mask(TIMES, parse_comfort(COMFORT, Path(".")))


def summer_hours(mask):
    return mask & np.isin(TIMES.month, [5, 6, 7, 8, 9])


def tm52(operative, outdoor=20.0):
    return tm52_criteria(TIMES, operative, np.full(len(TIMES), outdoor), occupied(), 1.0)


# ------------------------------------------------------------------------------------------- #
# Hand-checked TM52 cases (constant outdoor 20 C: T_rm = 20, T_max = 28.4 C)
# ------------------------------------------------------------------------------------------- #
def test_no_exceedance_passes_all_criteria():
    result = tm52(np.full(len(TIMES), T_MAX_20))
    assert result["hours"] == 153 * 10  # 153 days from May to September, 10 occupied hours each
    assert (result["tm52_hours_pct"], result["tm52_daily_weighted_max"], result["tm52_peak_delta_K"],
            result["tm52_criteria_failed"]) == (0.0, 0.0, 0.0, 0.0)


def test_criterion_1_only():
    """6 hours a day at dT = 1 on 10 days: 60 h = 3.92 % > 3 %; W_e = 6 per day (not above 6); peak 1."""
    operative = np.full(len(TIMES), T_MAX_20)
    days = pd.date_range("2023-07-01", periods=10, freq="D")
    hot = np.isin(TIMES.normalize(), days) & (TIMES.hour >= 8) & (TIMES.hour < 14)
    operative[hot] = T_MAX_20 + 1.0
    result = tm52(operative)
    assert result["tm52_hours_pct"] == pytest.approx(60 / 1530 * 100)
    assert result["tm52_daily_weighted_max"] == 6.0 and result["tm52_peak_delta_K"] == 1.0
    assert result["tm52_criteria_failed"] == 1.0


def test_criteria_2_and_3_make_a_zone_overheat():
    """One day: 3 hours at dT = 3 (W_e = 9 > 6) and one hour at dT = 5 (> 4 K): two criteria failed."""
    operative = np.full(len(TIMES), T_MAX_20)
    day = TIMES.normalize() == pd.Timestamp("2023-08-10")
    operative[day & np.isin(TIMES.hour, [10, 11, 12])] = T_MAX_20 + 3.0
    operative[day & (TIMES.hour == 13)] = T_MAX_20 + 5.0
    result = tm52(operative)
    assert result["tm52_daily_weighted_max"] == 3 * 3 + 5
    assert result["tm52_peak_delta_K"] == 5.0
    assert result["tm52_hours_pct"] == pytest.approx(4 / 1530 * 100)
    assert result["tm52_criteria_failed"] == 2.0


def test_rounding_months_and_occupancy():
    operative = np.full(len(TIMES), T_MAX_20 + 0.49)  # rounds to 0 everywhere
    assert tm52(operative)["tm52_peak_delta_K"] == 0.0
    operative[TIMES == pd.Timestamp("2023-06-05 09:00")] = T_MAX_20 + 0.5  # rounds up to 1
    assert tm52(operative)["tm52_peak_delta_K"] == 1.0
    outside = np.full(len(TIMES), T_MAX_20)
    outside[(TIMES.month == 4) | (TIMES.hour == 3)] = T_MAX_20 + 10  # April, and 03:00 (unoccupied)
    assert tm52(outside)["tm52_criteria_failed"] == 0.0


def test_running_mean_is_limited_to_the_adaptive_range():
    # Outdoor 5 C: T_rm limited to 10 C, T_max = 25.1 C; outdoor 35 C: limited to 30 C, T_max = 31.7 C.
    assert tm52(np.full(len(TIMES), 0.33 * 10 + 21.8 + 1.0), outdoor=5.0)["tm52_peak_delta_K"] == 1.0
    assert tm52(np.full(len(TIMES), 0.33 * 30 + 21.8 + 2.0), outdoor=35.0)["tm52_peak_delta_K"] == 2.0


def test_free_running_needs_both_maximum_powers_at_zero():
    def run(**dynamic):
        return SimpleNamespace(manifest={"configuration": {"dynamic": dict(plants=False, **dynamic)}})
    assert is_free_running(run(heating_max_power=0.0, cooling_max_power=0.0))
    assert is_free_running(run(heating_max_power=0, cooling_max_power=-0.0))
    assert not is_free_running(run(heating_max_power=0.0, cooling_max_power=None))
    assert not is_free_running(run(heating_max_power=1000.0, cooling_max_power=0.0))
    assert not is_free_running(run(heating_max_power=False, cooling_max_power=False))
    assert not is_free_running(SimpleNamespace(manifest={}))


# ------------------------------------------------------------------------------------------- #
# Engine on a synthetic Dynamic_RC run
# ------------------------------------------------------------------------------------------- #
def write_run(folder: Path, free_running: bool, zones: dict) -> None:
    folder.mkdir(parents=True)
    months = [f"2023-{m:02d}" for m in range(1, 13)]
    common = dict(model="Dynamic_RC 5R1C", representation="sum_of_independent_zones", resolution="dynamic")
    pd.DataFrame([dict(period_id=m, total_imported_carrier_kWh=1.0, building_id="A", building_name="A", **common)
                  for m in months]).to_csv(folder / "energy_monthly.csv", index=False)
    pd.DataFrame([dict(period_id=m, service="zone_heating", technology="t", carrier="electricity",
                       generator_output_kWh=1.0, delivered_kWh=1.0, building_id="A", building_name="A", **common)
                  for m in months]).to_csv(folder / "service_monthly.csv", index=False)
    power = 0.0 if free_running else None
    manifest = dict(status="complete", thermal_boundary="b", excluded_services=[],
                    input_hashes={"geometry": "g", "weather_epw": hashlib.sha256(EPW.read_bytes()).hexdigest()},
                    configuration={"inputs": {"calendar_year": 2023, "time_steps_per_hour": 1,
                                              "azimuth_subdivisions": 8},
                                   "dynamic": {"plants": False, "heating_max_power": power,
                                               "cooling_max_power": power}},
                    cases=[dict(building_id="A", model="Dynamic_RC 5R1C", representation="sum_of_independent_zones",
                                currency="EUR")], buildings=[dict(building_id="A", pv_capacity_kWp=0.0)])
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    case = folder / "cases" / output_component("A") / output_component("Dynamic_RC_5R1C")
    case.mkdir(parents=True)
    columns = {}
    for zone, operative in zones.items():
        columns.update({f"zone_{zone}_air_temperature": operative, f"zone_{zone}_mean_radiant_temperature": operative,
                        f"zone_{zone}_operative_temperature": operative,
                        f"zone_{zone}_relative_humidity": np.full(len(TIMES), 0.5)})
    frame = pd.DataFrame(columns, index=pd.Index(TIMES, name="time"))
    frame.insert(0, "air_temperature", 0.0)
    frame.to_csv(case / "thermal_dynamic.csv")


def write_facts(folder: Path, areas: dict) -> Path:
    folder.mkdir(parents=True)
    rows = [("A", "", "net_conditioned_area_m2", sum(areas.values()))]
    rows += [("A", zone, "net_conditioned_area_m2", area) for zone, area in areas.items()]
    pd.DataFrame([dict(building_id=b, zone_id=z, fact_id=f, value=v, unit="m2", source="t") for b, z, f, v in rows],
                 columns=list(FACT_COLUMNS)).to_csv(folder / "building_facts.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps(dict(status="complete", tool="dt-building-facts",
                                                          input_hashes={"geometry": "g"})), encoding="utf-8")
    return folder / "building_facts.csv"


def run_kpis(folder: Path, free_running: bool, zones: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    write_run(folder / "run", free_running, zones)
    facts = write_facts(folder / "facts", {zone: 100.0 for zone in zones})
    settings = dict(schema_version="1.0", settings_id="r", catalogue=str(CATALOGUE), select=["R1", "R2", "IEQ2"],
                    area_basis="net_conditioned_area_m2",
                    sources=dict(facts=str(facts), energy_runs=[dict(
                        run_id="free", scenario_id="baseline", results=str(folder / "run"), model="Dynamic_RC 5R1C",
                        representations=["sum_of_independent_zones"])]),
                    comfort={**COMFORT, "weather_epw": str(EPW)})
    (folder / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    kpi_main(["--settings", str(folder / "settings.json"), "--output", str(folder / "kpi")])
    kpis = pd.read_csv(folder / "kpi" / "kpis.csv", dtype=str, keep_default_na=False)
    coverage = pd.read_csv(folder / "kpi" / "coverage.csv", keep_default_na=False)
    return kpis, coverage


def zone_series():
    rng = np.random.default_rng(3)
    base = 24 + 4 * np.sin(2 * np.pi * (np.arange(len(TIMES)) - 2000) / 8760) + rng.normal(0, 1.5, len(TIMES))
    return {"upper": base + 3.0, "lower": base}


def value(kpis, variant, scope, zone=""):
    part = kpis[(kpis.variant == variant) & (kpis.scope == scope) & (kpis.zone_id == zone)]
    assert len(part) == 1, part
    return float(part.iloc[0].value)


def test_engine_rows_equal_the_function_and_the_building_takes_the_worst_zone(tmp_path):
    zones = zone_series()
    kpis, coverage = run_kpis(tmp_path, True, zones)
    from dt_prototype.common.preprocessing.weather import process_epw
    outdoor = process_epw(EPW, year=2023).df.temp_air.to_numpy()
    expected = {zone: tm52_criteria(TIMES, series, outdoor, occupied(), 1.0) for zone, series in zones.items()}
    for variant, key in (("tm52", "tm52_criteria_failed"), ("tm52_hours_exceedance", "tm52_hours_pct"),
                         ("tm52_daily_weighted_exceedance", "tm52_daily_weighted_max"),
                         ("tm52_upper_limit", "tm52_peak_delta_K")):
        for zone in zones:
            assert value(kpis, variant, "zone", zone) == pytest.approx(expected[zone][key])
        assert value(kpis, variant, "building") == pytest.approx(max(e[key] for e in expected.values()))
    assert value(kpis, "tm52", "building") >= 1  # the warmer zone overheats on at least one criterion
    # R2 is the complement of IEQ2 on the same free-running run.
    ieq2 = kpis[(kpis.kpi_id == "IEQ2") & (kpis.scope == "building")].iloc[0]
    assert value(kpis, "thermal_autonomy", "building") == pytest.approx(100.0 - float(ieq2.value))
    assert set(coverage[coverage.kpi_id.isin(["R1", "R2"])].outcome) == {"computed"}


def test_runs_with_heating_or_cooling_are_not_used_for_r1_and_r2(tmp_path):
    kpis, coverage = run_kpis(tmp_path, False, zone_series())
    rows = coverage[coverage.kpi_id.isin(["R1", "R2"])]
    assert set(rows.outcome) == {"missing_stream"} and set(rows.reason) == {FREE_RUNNING}
    assert not kpis.kpi_id.isin(["R1", "R2"]).any()
    assert (kpis.kpi_id == "IEQ2").any()  # comfort rows without free_running are unaffected


def _catalogue(tmp_path, **changes):
    base = dict(kpi_id="X1", variant="a", name="X", family="F", unit="-", source_class="calculated",
                rule_kind="exceedance", basis="simulated", numerator="thermal.dynamic:operative_temperature",
                denominator="", params='{"output":"tm52_criteria_failed","free_running":true}', status="active",
                catalogue_method="", notes="")
    base.update(changes)
    path = tmp_path / "catalogue.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(CATALOGUE_COLUMNS)
        writer.writerow([base[column] for column in CATALOGUE_COLUMNS])
    return path


def test_catalogue_checks_the_tm52_rows(tmp_path):
    assert load_catalogue(_catalogue(tmp_path))[0].params["free_running"] is True
    with pytest.raises(ValueError, match="TM52 outputs read"):
        load_catalogue(_catalogue(tmp_path, numerator="thermal.dynamic:air_temperature"))
    with pytest.raises(ValueError, match="free_running must be true"):
        load_catalogue(_catalogue(tmp_path, params='{"output":"tm52_hours_pct","free_running":false}'))
    rows = {row.key: row for row in load_catalogue(CATALOGUE)}
    assert {("R1", "tm52"), ("R1", "tm52_hours_exceedance"), ("R1", "tm52_daily_weighted_exceedance"),
            ("R1", "tm52_upper_limit"), ("R2", "thermal_autonomy")} <= {k for k, r in rows.items()
                                                                      if r.status == "active"}


# ------------------------------------------------------------------------------------------- #
# A real free-running run (existing inputs only)
# ------------------------------------------------------------------------------------------- #
def test_free_running_example_building_gives_r1_and_r2(tmp_path):
    inputs = prepare_setup(load_setup(ROOT / "configs" / "parametric_example.json"), tmp_path / "inputs", {})
    project = json.loads((inputs / "project.json").read_text(encoding="utf-8"))
    project["dynamic"].update(heating_max_power=0.0, cooling_max_power=0.0)
    (inputs / "project.json").write_text(json.dumps(project, indent=2), encoding="utf-8")
    run_project(inputs / "project.json", inputs / "energy.json", tmp_path / "run", engine="Dynamic_RC", model="5R1C",
                zone_mode="sum", vb_solar="direct", vb_options=VBOptions(), diagnostics="core",
                progress=lambda *a, **k: None)
    annual = pd.read_csv(tmp_path / "run" / "energy_annual.csv")
    assert annual.zone_heating_kWh.abs().max() == 0 and annual.zone_cooling_kWh.abs().max() == 0
    facts_main(["--config", str(inputs / "project.json"), "--output", str(tmp_path / "facts")])
    settings = dict(schema_version="1.0", settings_id="free", catalogue=str(CATALOGUE), select=["R1", "R2"],
                    area_basis="net_conditioned_area_m2",
                    sources=dict(facts=str(tmp_path / "facts" / "building_facts.csv"), energy_runs=[dict(
                        run_id="free", scenario_id="free_running", results=str(tmp_path / "run"),
                        model="Dynamic_RC 5R1C", representations=["sum_of_independent_zones"])]),
                    comfort={**COMFORT, "weather_epw": project["inputs"]["weather_epw"]})
    (tmp_path / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    kpi_main(["--settings", str(tmp_path / "settings.json"), "--output", str(tmp_path / "kpi")])
    kpis = pd.read_csv(tmp_path / "kpi" / "kpis.csv", dtype=str, keep_default_na=False)
    building = kpis[kpis.scope == "building"]
    assert set(building.variant) == {"tm52", "tm52_hours_exceedance", "tm52_daily_weighted_exceedance",
                                     "tm52_upper_limit", "thermal_autonomy"}
    values = building.set_index("variant").value.astype(float)
    assert values["tm52"] in (0.0, 1.0, 2.0, 3.0) and 0.0 <= values["thermal_autonomy"] <= 100.0
    assert (kpis[kpis.scope == "zone"].kpi_id == "R1").sum() == 4 * 3  # three zones
