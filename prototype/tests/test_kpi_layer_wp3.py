"""WP3: paired runs, recorded values, targets, E12, asset results, payback and compliance."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from dt_prototype.common.building_facts import FACT_COLUMNS
from dt_prototype.postprocessing import rules
from dt_prototype.postprocessing.engine import calculate
from dt_prototype.postprocessing.settings import load_settings
from dt_prototype.postprocessing.streams import read_targets

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
MONTHS = [f"2023-{month:02d}" for month in range(1, 13)]
COLUMNS = ("total_imported_carrier_kWh", "pv_self_consumed_kWh", "solar_thermal_used_kWh", "pv_generation_kWh",
           "import_primary_total_kWh", "import_primary_renewable_kWh", "import_primary_nonrenewable_kWh",
           "net_primary_total_kWh", "grid_import_kWh", "gross_electricity_kWh", "import_carbon_kgCO2e",
           "net_carbon_kgCO2e", "import_energy_cost", "net_energy_cost")
# Monthly values; annual = 12 x monthly.
BASE = {"A": dict(total_imported_carrier_kWh=100, pv_self_consumed_kWh=10, solar_thermal_used_kWh=5,
                  pv_generation_kWh=12, import_primary_total_kWh=100, import_primary_renewable_kWh=20,
                  import_primary_nonrenewable_kWh=80, net_primary_total_kWh=100, grid_import_kWh=40,
                  gross_electricity_kWh=50, import_carbon_kgCO2e=10, net_carbon_kgCO2e=10,
                  import_energy_cost=20, net_energy_cost=20),
        "B": dict(total_imported_carrier_kWh=50, pv_self_consumed_kWh=0, solar_thermal_used_kWh=0,
                  pv_generation_kWh=0, import_primary_total_kWh=50, import_primary_renewable_kWh=10,
                  import_primary_nonrenewable_kWh=40, net_primary_total_kWh=50, grid_import_kWh=20,
                  gross_electricity_kWh=20, import_carbon_kgCO2e=5, net_carbon_kgCO2e=5,
                  import_energy_cost=12, net_energy_cost=12)}
RETROFIT = {"A": dict(BASE["A"], total_imported_carrier_kWh=60, import_primary_total_kWh=40, net_energy_cost=10),
            "B": dict(BASE["B"])}
SERVICES = [  # building, service, technology, carrier, output, delivered (per month)
    ("A", "zone_heating", "hp_a", "electricity", 30.0, 10.0),
    ("A", "zone_cooling", "hp_a", "electricity", 25.0, 10.0),
    ("A", "dhw", "boiler_a", "natural_gas", 9.0, 10.0),
    ("B", "zone_heating", "boiler_b", "natural_gas", 45.0, 50.0),
]
AREA = {"A": 100.0, "B": 300.0}


def write_run(folder, energy, sample="", weather="weather", boundary="synthetic", resolution="monthly"):
    folder.mkdir(parents=True)
    common = dict(model="Monthly_SS", representation="native_single_zone", resolution=resolution)
    pd.DataFrame([dict(period_id=m, **{c: float(v[c]) for c in COLUMNS}, building_id=b, building_name=b, **common)
                  for b, v in energy.items() for m in MONTHS]).to_csv(folder / "energy_monthly.csv", index=False)
    pd.DataFrame([dict(period_id=m, service=s, technology=t, carrier=c, generator_output_kWh=o, delivered_kWh=d,
                       building_id=b, building_name=b, **common)
                  for b, s, t, c, o, d in SERVICES if b in energy for m in MONTHS]).to_csv(
        folder / "service_monthly.csv", index=False)
    manifest = dict(status="complete", thermal_boundary=boundary, excluded_services=["storage"],
                    input_hashes={"geometry": "g", "weather_epw": weather},
                    cases=[dict(building_id=b, model="Monthly_SS", representation="native_single_zone",
                                currency="EUR") for b in energy],
                    buildings=[dict(building_id=b, pv_capacity_kWp=0.0) for b in energy])
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def write_facts(folder):
    folder.mkdir(parents=True)
    pd.DataFrame([dict(building_id=b, zone_id="", fact_id="net_conditioned_area_m2", value=a, unit="m2",
                       source="test") for b, a in AREA.items()], columns=list(FACT_COLUMNS)).to_csv(
        folder / "building_facts.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps(dict(status="complete", tool="dt-building-facts",
                                                          input_hashes={"geometry": "g"})), encoding="utf-8")


def write_assessment(folder, missing_mci=False):
    folder.mkdir(parents=True)
    rows = [("A", "LCA", "gwp_total", "A1-A5", "kg CO2e", 15000, "", 30, ""),
            ("A", "LCA", "gwp_total", "B4", "kg CO2e", 3000, "", 30, ""),
            ("A", "LCC", "global_cost", "whole_life", "EUR", 60000, "", 30, "EUR"),
            ("A", "LCC", "investment_cost", "initial", "EUR", 10000, "", 30, "EUR"),
            ("A", "MCI", "mci", "current_asset", "1", 0.6, 1000, "", ""),
            ("B", "LCA", "gwp_total", "A1-A5", "kg CO2e", 30000, "", 30, ""),
            ("B", "LCC", "global_cost", "whole_life", "EUR", 90000, "", 30, "EUR"),
            ("B", "LCC", "investment_cost", "initial", "EUR", 5000, "", 30, "EUR"),
            ("B", "MCI", "mci", "current_asset", "1", 0.3, 3000, "", "")]
    frame = pd.DataFrame([dict(assessment_id="retrofit-assets", building_id=b, module=m, metric_id=k,
                               life_cycle_stage=s, unit=u, value_basis="full_study_period", study_period_years=y,
                               currency=c, price_year=2026 if c else "", asset_count=1, complete_asset_count=1,
                               missing_asset_count=0, not_applicable_asset_count=0, value=v, mass_kg=w,
                               status="complete") for b, m, k, s, u, v, w, y, c in rows])
    if missing_mci:
        frame = frame.astype({"value": object})
        frame.loc[frame.metric_id.eq("mci") & frame.building_id.eq("B"), ["value", "status"]] = ["", "missing"]
    frame.to_csv(folder / "building_asset_results.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps(dict(status="complete")), encoding="utf-8")


def write_csv(path, rows, columns):
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False)
    return path


TARGET_COLUMNS = ["kpi_id", "variant", "scope", "comparator", "value", "value_high", "unit", "source", "note"]
RECORDED_COLUMNS = ["kpi_id", "variant", "building_id", "scenario_id", "period", "value", "unit", "method", "source",
                    "evidence", "recorded_on", "status"]


@pytest.fixture()
def case(tmp_path):
    write_run(tmp_path / "base", BASE)
    write_run(tmp_path / "retro", RETROFIT)
    write_facts(tmp_path / "facts")
    write_assessment(tmp_path / "assets")
    return tmp_path


def settings(folder, *, pairs=True, assessment=True, methods=("on_site_share", "iso52000_rer"),
             ambient=("hp_a",), targets=None, recorded=None, select="all", operation="base", **extra):
    runs = [dict(run_id=r, scenario_id=s, results=str(folder / r), model="Monthly_SS",
                 representations=["native_single_zone"]) for r, s in (("base", "baseline"), ("retro", "retrofit"))]
    sources = dict(facts=str(folder / "facts" / "building_facts.csv"), energy_runs=runs,
                   pairs=[dict(baseline="base", alternative="retro")] if pairs else [],
                   assessment=dict(results=str(folder / "assets"), assessment_id="retrofit-assets",
                                   scenario_id="retrofit", operation_run=operation) if assessment else None,
                   recorded=recorded)
    data = dict(schema_version="1.0", settings_id="wp3", catalogue=str(CATALOGUE), select=select,
                area_basis="net_conditioned_area_m2", sources=sources, targets=targets,
                renewable_share=dict(methods=list(methods), ambient_heat_technologies=list(ambient), k_exp=0),
                **extra)
    path = folder / "settings.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def one(kpis, kpi_id, variant, scope="building", building_id="", **where):
    rows = kpis[(kpis.kpi_id == kpi_id) & (kpis.variant == variant) & (kpis.scope == scope)
                & (kpis.building_id == building_id)]
    for key, value in where.items():
        rows = rows[rows[key] == value]
    assert len(rows) == 1, (kpi_id, variant, scope, building_id, len(rows))
    return rows.iloc[0]


def outcome(coverage, key):
    kpi, variant = key.split(":")
    return coverage[(coverage.kpi_id == kpi) & (coverage.variant == variant)].iloc[0]


# --- E12 ----------------------------------------------------------------------

def test_renewable_share_both_methods_with_a_heat_pump(case):
    _, _, kpis, _, _ = calculate(settings(case, pairs=False, assessment=False))
    # A: on-site = 120 + 60; final = 1200 + 180.
    on_site = one(kpis, "E12", "on_site_share", building_id="A", source_run_id="base")
    assert float(on_site.value) == pytest.approx(100 * 180 / 1380, rel=1e-12)
    assert on_site.status == "assumed_monthly_factor"
    # A: ambient = (30 - 10) x 12 of the heating heat pump only (cooling and the boiler excluded).
    rer = one(kpis, "E12", "iso52000_rer", building_id="A", source_run_id="base")
    assert float(rer.value) == pytest.approx(100 * (240 + 120 + 60 + 240) / (660 + 960), rel=1e-12)
    rer_b = one(kpis, "E12", "iso52000_rer", building_id="B", source_run_id="base")
    assert float(rer_b.value) == pytest.approx(100 * 120 / 600, rel=1e-12)
    portfolio = one(kpis, "E12", "iso52000_rer", scope="portfolio", source_run_id="base")
    assert float(portfolio.value) == pytest.approx(100 * (660 + 120) / (1620 + 600), rel=1e-12)


def test_iso_ratio_without_declared_heat_pumps_is_flagged_not_silent(case):
    _, _, kpis, _, _ = calculate(settings(case, pairs=False, assessment=False, ambient=()))
    rer = one(kpis, "E12", "iso52000_rer", building_id="A", source_run_id="base")
    assert float(rer.value) == pytest.approx(100 * 420 / 1380, rel=1e-12)
    assert "no_ambient_heat_declared" in rer.status


def test_unlisted_method_is_not_selected_and_k_exp_is_not_guessed(case):
    _, _, kpis, coverage, _ = calculate(settings(case, pairs=False, assessment=False, methods=("on_site_share",)))
    assert outcome(coverage, "E12:iso52000_rer").outcome == "not_selected"
    assert not ((kpis.kpi_id == "E12") & (kpis.variant == "iso52000_rer")).any()
    data = json.loads(settings(case).read_text())
    data["renewable_share"]["k_exp"] = 1
    (case / "settings.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="k_exp"):
        load_settings(case / "settings.json")


def test_hand_calculated_rule_functions():
    assert rules.ambient_heat([30, 9], [10, 10]).tolist() == [20.0, 0.0]
    value, status = rules.on_site_share([0], [0], [0])
    assert math.isnan(value[0]) and status[0] == "undefined_zero_denominator"
    assert rules.delta([100.0], [120.0], "absolute")[0].tolist() == [-20.0]
    assert rules.delta([100.0], [120.0], "percent")[0].tolist() == [-20.0]
    assert rules.payback([1000.0], [0.0])[1].tolist() == ["no_payback"]
    with pytest.raises(ValueError):
        rules.payback([-1.0], [1.0])


# --- pairs ----------------------------------------------------------------------

def test_paired_savings_building_and_portfolio(case):
    _, _, kpis, _, _ = calculate(settings(case, assessment=False))
    e3 = one(kpis, "E3", "simulated_pair", building_id="A")
    assert float(e3.value) == pytest.approx(40.0, rel=1e-12)
    assert e3.source_run_id == "retro" and e3.baseline_run_id == "base" and e3.scenario_id == "retrofit"
    assert float(one(kpis, "E3", "simulated_pair", building_id="B").value) == 0.0
    assert float(one(kpis, "E3", "simulated_pair", scope="portfolio").value) == pytest.approx(
        100 * 480 / 1800, rel=1e-12)
    assert float(one(kpis, "E13", "reduction", building_id="A").value) == pytest.approx(60.0, rel=1e-12)
    c4 = one(kpis, "C4", "simulated_pair", scope="portfolio")
    assert float(c4.value) == 0.0 and c4.unit == "kgCO2e/yr"


@pytest.mark.parametrize("change, message", [
    (dict(sample="s1"), "sample_id"),
    (dict(weather="other"), "weather"),
    (dict(boundary="other"), "thermal_boundary"),
])
def test_pairs_with_different_support_are_rejected(tmp_path, change, message):
    write_run(tmp_path / "base", BASE)
    write_run(tmp_path / "retro", RETROFIT, **{k: v for k, v in change.items() if k != "sample"})
    write_facts(tmp_path / "facts")
    write_assessment(tmp_path / "assets")
    path = settings(tmp_path)
    if "sample" in change:
        data = json.loads(path.read_text())
        data["sources"]["energy_runs"][1]["sample_id"] = change["sample"]
        path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=message):
        calculate(path)


def test_pairs_with_different_buildings_are_rejected(tmp_path):
    write_run(tmp_path / "base", BASE)
    write_run(tmp_path / "retro", {"A": RETROFIT["A"]})
    write_facts(tmp_path / "facts")
    write_assessment(tmp_path / "assets")
    with pytest.raises(ValueError, match="identical buildings"):
        calculate(settings(tmp_path))


def test_without_pairs_paired_rows_are_missing_streams(case):
    _, _, kpis, coverage, _ = calculate(settings(case, pairs=False))
    row = outcome(coverage, "E3:simulated_pair")
    assert row.outcome == "missing_stream" and "pairs" in row.reason
    assert outcome(coverage, "EC3:simulated_pair").outcome == "missing_stream"


# --- assets and payback -----------------------------------------------------------

def test_asset_kpis_are_hand_calculable(case):
    _, _, kpis, _, _ = calculate(settings(case))
    assert float(one(kpis, "C3", "upfront_a1_a5", building_id="A").value) == 150.0
    assert float(one(kpis, "C3", "upfront_a1_a5", scope="portfolio").value) == 112.5
    assert float(one(kpis, "C2", "life_cycle", building_id="A").value) == pytest.approx(6.0, rel=1e-12)
    assert float(one(kpis, "C2", "life_cycle", scope="portfolio").value) == pytest.approx(4.0, rel=1e-12)
    assert float(one(kpis, "C2", "with_operation", building_id="A").value) == pytest.approx(7.2, rel=1e-12)
    assert float(one(kpis, "C2", "with_operation", scope="portfolio").value) == pytest.approx(4.45, rel=1e-12)
    ec5 = one(kpis, "EC5", "lcc", building_id="B")
    assert float(ec5.value) == pytest.approx(10.0, rel=1e-12) and ec5.unit == "EUR/m2/yr"
    assert float(one(kpis, "CIR1", "mci", scope="portfolio").value) == pytest.approx(0.375, rel=1e-12)
    assert float(one(kpis, "CIR1", "mci", building_id="B").value) == 0.3
    assert float(one(kpis, "EC8", "capex", building_id="A").value) == 100.0
    assert one(kpis, "C3", "upfront_a1_a5", building_id="A").scenario_id == "retrofit"


def test_payback_on_the_paired_cost_saving(case):
    _, _, kpis, _, _ = calculate(settings(case))
    a = one(kpis, "EC3", "simulated_pair", building_id="A")
    assert float(a.value) == pytest.approx(10000 / 120, rel=1e-12) and a.unit == "yr"
    b = one(kpis, "EC3", "simulated_pair", building_id="B")
    assert math.isnan(float(b.value)) and b.status == "no_payback"
    assert float(one(kpis, "EC3", "simulated_pair", scope="portfolio").value) == pytest.approx(15000 / 120, rel=1e-12)


def test_missing_asset_result_is_explicit(tmp_path):
    write_run(tmp_path / "base", BASE)
    write_run(tmp_path / "retro", RETROFIT)
    write_facts(tmp_path / "facts")
    write_assessment(tmp_path / "assets", missing_mci=True)
    _, _, kpis, _, _ = calculate(settings(tmp_path))
    b = one(kpis, "CIR1", "mci", building_id="B")
    assert math.isnan(float(b.value)) and b.status == "asset_result_missing"
    assert one(kpis, "CIR1", "mci", scope="portfolio").status == "asset_result_missing"


def test_c2_with_operation_needs_the_operation_run(case):
    _, _, _, coverage, _ = calculate(settings(case, operation=None))
    assert outcome(coverage, "C2:with_operation").outcome == "missing_stream"
    assert outcome(coverage, "C2:life_cycle").outcome == "computed"


# --- recorded values ------------------------------------------------------------

def recorded_file(folder, rows):
    return str(write_csv(folder / "recorded.csv", rows, RECORDED_COLUMNS))


def test_recorded_values_pass_through_and_absent_ones_are_listed(case):
    path = recorded_file(case, [
        ("SA1", "recorded", "A", "retrofit", "2026", 85, "score", "NEB method", "assessor", "report.pdf",
         "2026-10-01", "complete"),
        ("OR8", "recorded", "", "retrofit", "2026", 88, "%", "SRI audit", "auditor", "", "2026-10-02",
         "provisional"),
        ("EC7", "recorded", "A", "baseline", "2025", 4.5, "EUR/m2/yr", "CMMS", "FM", "", "2026-01-15", "complete"),
    ])
    _, _, kpis, coverage, _ = calculate(settings(case, recorded=path))
    sa1 = one(kpis, "SA1", "recorded", building_id="A")
    assert float(sa1.value) == 85.0 and sa1.basis == "recorded" and sa1.source_run_id == "recorded"
    or8 = one(kpis, "OR8", "recorded", scope="portfolio")
    assert or8.status == "provisional"
    assert outcome(coverage, "CON2:recorded").outcome == "recorded_missing"
    assert outcome(coverage, "EC7:recorded").outcome == "computed"


@pytest.mark.parametrize("row, message", [
    (("SA1", "recorded", "A", "r", "2026", 85, "%", "", "s", "", "2026-10-01", "complete"), "must be in"),
    (("E1", "imported_carriers", "A", "r", "2026", 85, "kWh/m2/yr", "", "s", "", "2026-10-01", "complete"),
     "not a recorded"),
    (("SA1", "recorded", "A", "r", "2026", 85, "score", "", "s", "", "01/10/2026", "complete"), "recorded_on"),
    (("SA1", "recorded", "A", "r", "2026", 85, "score", "", "s", "", "2026-10-01", "maybe"), "status"),
    (("SA1", "recorded", "A", "r", "2026", "high", "score", "", "s", "", "2026-10-01", "complete"), "finite"),
])
def test_invalid_recorded_rows_are_rejected(case, row, message):
    with pytest.raises(ValueError, match=message):
        calculate(settings(case, recorded=recorded_file(case, [row])))


def test_duplicate_recorded_rows_are_rejected(case):
    row = ("SA1", "recorded", "A", "r", "2026", 85, "score", "", "s", "", "2026-10-01", "complete")
    with pytest.raises(ValueError, match="duplicate"):
        calculate(settings(case, recorded=recorded_file(case, [row, row])))


def test_without_recorded_source_rows_are_missing_streams(case):
    _, _, _, coverage, _ = calculate(settings(case))
    assert outcome(coverage, "SA1:recorded").outcome == "missing_stream"


# --- targets and compliance --------------------------------------------------------

@pytest.mark.parametrize("value, comparator, low, high, expected", [
    (0.2, "<", 0.2, None, False), (0.2, "<=", 0.2, None, True), (25, ">=", 25, None, True),
    (25, ">", 25, None, False), (3.5, "between", 3.5, 6, True), (6, "between", 3.5, 6, True),
    (6.0001, "between", 3.5, 6, False), (float("nan"), "<", 1, None, None),
])
def test_target_comparators_at_the_boundary(value, comparator, low, high, expected):
    assert rules.target_met(value, comparator, low, high) is expected


def targets_file(folder, rows):
    return str(write_csv(folder / "targets.csv", rows, TARGET_COLUMNS))


def test_targets_are_joined_to_kpi_rows(case):
    path = targets_file(case, [
        ("E3", "simulated_pair", "building", ">=", 40, "", "%", "test", ""),
        ("E3", "simulated_pair", "portfolio", ">=", 30, "", "%", "test", ""),
        ("E12", "on_site_share", "all", "between", 10, 20, "%", "test", ""),
    ])
    _, _, kpis, _, _ = calculate(settings(case, targets=path))
    a = one(kpis, "E3", "simulated_pair", building_id="A")
    assert (a.target_comparator, a.target_value, a.target_met) == (">=", "40.0", "true")
    assert one(kpis, "E3", "simulated_pair", building_id="B").target_met == "false"
    assert one(kpis, "E3", "simulated_pair", scope="portfolio").target_met == "false"
    e12 = one(kpis, "E12", "on_site_share", building_id="A", source_run_id="base")
    assert e12.target_value_high == "20.0" and e12.target_met == "true"
    assert one(kpis, "E1", "imported_carriers", building_id="A", source_run_id="base").target_comparator == ""


@pytest.mark.parametrize("row, message", [
    (("E99", "x", "all", "<", 1, "", "%", "", ""), "neither"),
    (("E3", "simulated_pair", "all", "<", 1, "", "kWh", "", ""), "must be in"),
    (("E3", "simulated_pair", "all", "between", 1, "", "%", "", ""), "value_high"),
    (("E3", "simulated_pair", "all", "~", 1, "", "%", "", ""), "comparator"),
    (("E3", "simulated_pair", "room", "<", 1, "", "%", "", ""), "scope"),
])
def test_invalid_targets_are_rejected(case, row, message):
    with pytest.raises(ValueError, match=message):
        calculate(settings(case, targets=targets_file(case, [row])))


def test_compliance_level_from_conditions_and_thresholds(case):
    path = targets_file(case, [
        ("E1", "nzeb_level:E1:imported_carriers", "all", "<=", 12, "", "kWh/m2/yr", "national rule", ""),
        ("E1", "nzeb_level:E12:iso52000_rer", "all", ">=", 40, "", "%", "national rule", ""),
    ])
    _, _, kpis, coverage, _ = calculate(settings(case, targets=path))
    a = one(kpis, "E1", "nzeb_level", building_id="A", source_run_id="base")
    assert float(a.value) == 1.0 and a.status == "complete"  # E1 = 12 (boundary), RER 40.7 %
    b = one(kpis, "E1", "nzeb_level", building_id="B", source_run_id="base")
    assert float(b.value) == 0.0 and b.status == "complete"  # RER 20 %
    zemb = one(kpis, "C1", "zemb_level", building_id="A", source_run_id="base")
    assert float(zemb.value) == 0.0 and zemb.status == "condition_threshold_missing"
    assert outcome(coverage, "E1:nzeb_level").outcome == "computed"


def test_compliance_is_false_when_a_condition_is_missing(case):
    path = targets_file(case, [
        ("E1", "nzeb_level:E1:imported_carriers", "all", "<=", 12, "", "kWh/m2/yr", "national rule", ""),
        ("E1", "nzeb_level:E12:iso52000_rer", "all", ">=", 40, "", "%", "national rule", ""),
    ])
    _, _, kpis, _, _ = calculate(settings(case, targets=path, methods=("on_site_share",)))
    a = one(kpis, "E1", "nzeb_level", building_id="A", source_run_id="base")
    assert float(a.value) == 0.0 and a.status == "condition_missing"


def test_default_spheere_targets_are_valid_and_editable(case):
    targets = read_targets(ROOT / "configs" / "targets_spheere.csv")
    keyed = {(row.kpi_id, row.variant): row for row in targets.itertuples()}
    assert keyed[("E14", "wall_max")].comparator == "<" and keyed[("E14", "wall_max")].value == 0.2
    assert keyed[("E16", "pv_density")].value == 25.0
    assert (keyed[("E15", "scop")].value, keyed[("E15", "scop")].value_high) == (3.5, 6.0)
    _, _, kpis, _, _ = calculate(settings(case, targets=str(ROOT / "configs" / "targets_spheere.csv")))
    e13 = one(kpis, "E13", "reduction", building_id="A")
    assert e13.target_met == "false" and e13.target_comparator == ">="  # 60 % < 80 %
