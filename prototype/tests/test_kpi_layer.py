"""WP2: catalogue-driven KPI layer (catalogue, settings, streams, rules, engine)."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import shutil

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.building_facts import FACT_COLUMNS
from dt_prototype.postprocessing import rules
from dt_prototype.postprocessing.catalogue import CATALOGUE_COLUMNS, load_catalogue, parse_reference
from dt_prototype.postprocessing.cli import main as kpi_main
from dt_prototype.postprocessing.engine import KPI_COLUMNS, OUTCOMES, calculate, run_kpis
from dt_prototype.postprocessing.settings import load_settings
from dt_prototype.postprocessing.streams import annual_from_monthly

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
MONTHS = [f"2023-{month:02d}" for month in range(1, 13)]

# Synthetic two-building run: monthly values are constant, so annual = 12 x monthly.
ENERGY = {
    "A": dict(total_imported_carrier_kWh=100.0, import_primary_total_kWh=200.0, import_primary_nonrenewable_kWh=150.0,
              import_primary_renewable_kWh=50.0, net_primary_total_kWh=200.0, pv_self_consumed_kWh=0.0,
              pv_generation_kWh=0.0, grid_import_kWh=40.0, gross_electricity_kWh=40.0, import_carbon_kgCO2e=10.0,
              net_carbon_kgCO2e=10.0, import_energy_cost=20.0, net_energy_cost=20.0),
    "B": dict(total_imported_carrier_kWh=50.0, import_primary_total_kWh=90.0, import_primary_nonrenewable_kWh=60.0,
              import_primary_renewable_kWh=30.0, net_primary_total_kWh=-30.0, pv_self_consumed_kWh=30.0,
              pv_generation_kWh=40.0, grid_import_kWh=20.0, gross_electricity_kWh=50.0, import_carbon_kgCO2e=5.0,
              net_carbon_kgCO2e=-1.0, import_energy_cost=12.0, net_energy_cost=-3.0),
}
AREA = {"A": 100.0, "B": 300.0}
SERVICES = [  # building, service, technology, carrier, generator_output, delivered (per month)
    ("A", "zone_heating", "hp_a", "electricity", 30.0, 10.0),
    ("A", "zone_cooling", "chiller_a", "electricity", 25.0, 10.0),
    ("B", "zone_heating", "boiler_b", "natural_gas", 90.0, 100.0),
    ("B", "ahu_heating", "hp_b", "electricity", 40.0, 10.0),
]
PV_KWP = {"A": 0.0, "B": 6.0}


def write_run(folder: Path, resolution="monthly", geometry="geometry-hash", months=MONTHS):
    folder.mkdir(parents=True)
    common = dict(model="Monthly_SS", representation="native_single_zone", resolution=resolution)
    rows = [dict(period_id=month, **values, building_id=bid, building_name=f"Building {bid}", **common)
            for bid, values in ENERGY.items() for month in months]
    pd.DataFrame(rows).to_csv(folder / "energy_monthly.csv", index=False)
    service = [dict(period_id=month, service=s, technology=t, carrier=c, generator_output_kWh=out, delivered_kWh=inp,
                    effective_performance=out / inp, building_id=bid, building_name=f"Building {bid}", **common)
               for bid, s, t, c, out, inp in SERVICES for month in months]
    pd.DataFrame(service).to_csv(folder / "service_monthly.csv", index=False)
    manifest = dict(status="complete", thermal_boundary="synthetic", input_hashes={"geometry": geometry},
                    cases=[dict(building_id=bid, model="Monthly_SS", representation="native_single_zone",
                                resolution=resolution, currency="EUR") for bid in ENERGY],
                    buildings=[dict(building_id=bid, pv_capacity_kWp=PV_KWP[bid]) for bid in ENERGY])
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def write_facts(folder: Path, geometry="geometry-hash"):
    folder.mkdir(parents=True)
    rows = [("A", "", "net_conditioned_area_m2", AREA["A"]), ("B", "", "net_conditioned_area_m2", AREA["B"]),
            ("A", "", "u_mean_wall_W_m2K", 0.3), ("B", "", "u_mean_wall_W_m2K", 0.2),
            ("A", "", "u_max_wall_W_m2K", 0.35), ("B", "", "u_max_wall_W_m2K", 0.2),
            ("A", "", "u_mean_roof_W_m2K", 0.25), ("A", "single", "net_conditioned_area_m2", AREA["A"])]
    pd.DataFrame([dict(building_id=b, zone_id=z, fact_id=f, value=v, unit="x", source="test")
                  for b, z, f, v in rows], columns=list(FACT_COLUMNS)).to_csv(folder / "building_facts.csv", index=False)
    (folder / "manifest.json").write_text(json.dumps(dict(status="complete", tool="dt-building-facts",
                                                          input_hashes={"geometry": geometry})), encoding="utf-8")
    return folder / "building_facts.csv"


def write_settings(folder: Path, **changes):
    settings = dict(schema_version="1.0", settings_id="test", catalogue=str(CATALOGUE), select="all",
                    area_basis="net_conditioned_area_m2",
                    sources=dict(facts=str(folder / "facts" / "building_facts.csv"),
                                 energy_runs=[dict(run_id="base", scenario_id="baseline", results=str(folder / "run"),
                                                   model="Monthly_SS", representations=["native_single_zone"])]),
                    carbon_price_per_kgCO2e=0.1)
    for key, value in changes.items():
        if value is None and key in settings:
            del settings[key]
        else:
            settings[key] = value
    path = folder / "settings.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    return path


@pytest.fixture()
def synthetic(tmp_path):
    write_run(tmp_path / "run")
    write_facts(tmp_path / "facts")
    return tmp_path


def _kpi(kpis, kpi_id, variant, scope="building", building_id="", **where):
    rows = kpis[(kpis.kpi_id == kpi_id) & (kpis.variant == variant) & (kpis.scope == scope)
                & (kpis.building_id == building_id)]
    for key, value in where.items():
        rows = rows[rows[key] == value]
    assert len(rows) == 1, (kpi_id, variant, scope, building_id, where, len(rows))
    return rows.iloc[0]


# --- rules ---------------------------------------------------------------

def test_rules_are_hand_calculable():
    values, statuses = rules.intensity([1200.0, 600.0], [100.0, 300.0])
    assert values.tolist() == [12.0, 2.0] and statuses.tolist() == ["complete", "complete"]
    values, _ = rules.intensity([6.0], [300.0], factor=1000)
    assert values.tolist() == [20.0]
    values, statuses = rules.ratio([360.0, 0.0], [480.0, 0.0], factor=100)
    assert values[0] == 75.0 and math.isnan(values[1])
    assert statuses.tolist() == ["complete", "undefined_zero_denominator"]
    values, statuses = rules.scaled([120.0], factor=0.1)
    assert values[0] == pytest.approx(12.0, rel=1e-15) and statuses.tolist() == ["complete"]
    assert rules.scaled([5.0], factor=0)[0].tolist() == [0.0]


@pytest.mark.parametrize("call", [
    lambda: rules.intensity([1.0], [0.0]),
    lambda: rules.ratio([1.0], [-1.0]),
    lambda: rules.ratio([1.0, 2.0], [1.0]),
    lambda: rules.scaled([np.nan]),
    lambda: rules.scaled([1.0], factor=-1),
    lambda: rules.ratio([np.inf], [1.0]),
])
def test_rules_reject_invalid_inputs(call):
    with pytest.raises(ValueError):
        call()


# --- catalogue -----------------------------------------------------------

def test_repository_catalogue_covers_all_70_codes():
    rows = load_catalogue(CATALOGUE)
    codes = {row.kpi_id for row in rows}
    assert len(codes) == 70
    status = {(row.kpi_id, row.variant): row.status for row in rows}
    for code in ("E7", "E8", "E10"):
        assert all(s == "future_release" for (k, _), s in status.items() if k == code)
    assert status[("IEQ3", "spheere_aqi")] == "future_release"
    assert "Foglio1 B16" in next(row.notes for row in rows if row.key == ("IEQ3", "spheere_aqi"))
    active = {row.kpi_id for row in rows if row.status == "active"}
    # Later work packages add active rows; these must stay active.
    assert {"E1", "E9", "E13", "E14", "E15", "E16", "C1", "EC1", "EC6", "R4"} <= active
    for row in rows:
        if row.status == "deferred":
            assert row.notes.startswith("WP"), row.key


def _catalogue_file(tmp_path, rows):
    path = tmp_path / "catalogue.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(CATALOGUE_COLUMNS)
        for row in rows:
            writer.writerow(row)
    return path


def _line(**changes):
    base = dict(kpi_id="X1", variant="a", name="X", family="F", unit="kWh/m2/yr", source_class="calculated",
                rule_kind="intensity", basis="simulated", numerator="energy.annual:grid_import_kWh",
                denominator="facts:net_conditioned_area_m2", params="", status="active", catalogue_method="",
                notes="")
    base.update(changes)
    return [base[column] for column in CATALOGUE_COLUMNS]


@pytest.mark.parametrize("changes, message", [
    (dict(rule_kind="magic"), "rule_kind"),
    (dict(rule_kind="delta"), "not implemented"),
    (dict(numerator="energy.annual"), "malformed"),
    (dict(numerator="weather.hourly:temp"), "unknown stream"),
    (dict(numerator="service.annual:x[service=]"), "malformed filter"),
    (dict(params='{"factr": 1}'), "unknown params"),
    (dict(params="[1]"), "JSON object"),
    (dict(params='{"factor": -1}'), "factor"),
    (dict(rule_kind="ratio", denominator="service.annual:delivered_kWh"), "same stream"),
    (dict(rule_kind="scaled"), "no denominator"),
    (dict(denominator=""), "needs a denominator"),
    (dict(denominator="energy.annual:gross_electricity_kWh"), "facts stream"),
    (dict(status="deferred"), "needs a note"),
    (dict(source_class="guess"), "source_class"),
    (dict(variant="Upper"), "variant"),
    (dict(rule_kind="scaled", numerator="facts:u_mean_wall_W_m2K", denominator=""), "scopes"),
])
def test_catalogue_rejects_malformed_rows(tmp_path, changes, message):
    with pytest.raises(ValueError, match=message):
        load_catalogue(_catalogue_file(tmp_path, [_line(**changes)]))


def test_catalogue_rejects_duplicates_and_wrong_header(tmp_path):
    with pytest.raises(ValueError, match="duplicate"):
        load_catalogue(_catalogue_file(tmp_path, [_line(), _line()]))
    path = tmp_path / "bad.csv"
    path.write_text("kpi_id,variant\nE1,a\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        load_catalogue(path)


def test_stream_reference_filters_parse():
    ref = parse_reference("service.annual:delivered_kWh[service=zone_heating|ahu_heating;carrier=electricity]")
    assert ref.stream == "service.annual" and ref.column == "delivered_kWh"
    assert ref.filters == (("service", ("zone_heating", "ahu_heating")), ("carrier", ("electricity",)))
    assert str(ref) == "service.annual:delivered_kWh[service=zone_heating|ahu_heating;carrier=electricity]"


# --- settings ------------------------------------------------------------

@pytest.mark.parametrize("changes, message", [
    (dict(colour="red"), "unknown fields"),
    (dict(area_basis="gross_floor_area_m2"), "area_basis"),
    (dict(schema_version="2.0"), "schema_version"),
    (dict(targets="targets.csv"), "targets"),
    (dict(comfort={"enabled": True}), "comfort"),
    (dict(select=[]), "select"),
    (dict(carbon_price_per_kgCO2e=-1), "carbon_price"),
    (dict(renewable_share={"methods": ["other"]}), "renewable_share"),
])
def test_settings_rejections(synthetic, changes, message):
    with pytest.raises(ValueError, match=message):
        load_settings(write_settings(synthetic, **changes))


def test_settings_reject_sources_that_would_be_ignored(synthetic):
    sources = dict(facts=None, energy_runs=[], pairs=[{"baseline": "a", "alternative": "b"}])
    with pytest.raises(ValueError, match="pairs"):
        load_settings(write_settings(synthetic, sources=sources))
    with pytest.raises(ValueError, match="recorded"):
        load_settings(write_settings(synthetic, sources=dict(recorded="recorded_kpis.csv")))
    run = dict(run_id="a", scenario_id="b", results="x", model="m", representations=["r"], extra=1)
    with pytest.raises(ValueError, match="unknown fields"):
        load_settings(write_settings(synthetic, sources=dict(energy_runs=[run])))


# --- streams -------------------------------------------------------------

def _months(**changes):
    frame = pd.DataFrame(dict(building_id="001", model="Monthly_SS", representation="native_single_zone",
                              resolution="monthly", period_id=MONTHS, grid_import_kWh=10.0))
    return frame.assign(**changes)


def test_monthly_tables_must_be_complete_and_unambiguous():
    annual = annual_from_monthly(_months())
    assert annual.grid_import_kWh.tolist() == [120.0] and annual.building_id.tolist() == ["001"]
    with pytest.raises(ValueError, match="12 months"):
        annual_from_monthly(_months().iloc[:11])
    with pytest.raises(ValueError, match="duplicate"):
        annual_from_monthly(pd.concat([_months(), _months(representation="sum_of_independent_zones")]))
    with pytest.raises(ValueError, match="finite"):
        annual_from_monthly(_months(grid_import_kWh=np.nan))
    with pytest.raises(ValueError, match="resolution"):
        annual_from_monthly(_months(resolution="weekly"))
    with pytest.raises(ValueError, match="YYYY-MM"):
        annual_from_monthly(_months(period_id=[f"2023/{m:02d}" for m in range(1, 13)]))


# --- engine on the synthetic run ------------------------------------------

def test_hand_calculated_kpis_on_synthetic_run(synthetic):
    _, catalogue, kpis, coverage, _ = calculate(write_settings(synthetic))
    assert len(coverage) == len(catalogue) and not coverage.duplicated(["kpi_id", "variant"]).any()
    assert set(coverage.outcome) <= set(OUTCOMES)
    # E1: 1200/100 and 600/300; portfolio is total energy / total area (4.5), not the mean (7.0).
    assert float(_kpi(kpis, "E1", "imported_carriers", building_id="A").value) == 12.0
    assert float(_kpi(kpis, "E1", "imported_carriers", building_id="B").value) == 2.0
    portfolio = _kpi(kpis, "E1", "imported_carriers", scope="portfolio")
    assert float(portfolio.value) == 4.5 and portfolio.representation == "native_single_zone"
    assert float(_kpi(kpis, "E13", "net_total", building_id="B").value) == pytest.approx(-1.2, rel=1e-12)
    assert float(_kpi(kpis, "E13", "renewable", scope="portfolio").value) == pytest.approx(960 / 400, rel=1e-12)
    # E9 and R4 on a monthly run carry the declared assumption; no PV is undefined, not zero.
    e9 = _kpi(kpis, "E9", "pv_self_consumption", building_id="B")
    assert float(e9.value) == 75.0 and e9.status == "assumed_monthly_factor"
    no_pv = _kpi(kpis, "E9", "pv_self_consumption", building_id="A")
    assert math.isnan(float(no_pv.value)) and no_pv.status == "undefined_zero_denominator"
    assert float(_kpi(kpis, "E9", "pv_self_consumption", scope="portfolio").value) == 75.0
    assert float(_kpi(kpis, "R4", "electricity", scope="portfolio").value) == pytest.approx(
        100 * 720 / 1080, rel=1e-12)
    # E15: electric generators only, one row per service and technology.
    scop = kpis[(kpis.kpi_id == "E15") & (kpis.variant == "scop") & (kpis.scope == "building")]
    assert sorted(scop.boundary_id) == ["service=ahu_heating|technology=hp_b|carrier=electricity",
                                        "service=zone_heating|technology=hp_a|carrier=electricity"]
    assert sorted(scop.value.astype(float)) == [3.0, 4.0]
    assert float(_kpi(kpis, "E15", "seer", building_id="A").value) == 2.5
    # E16: 6 kWp x 1000 / 300 m2; portfolio 6000 / 400.
    assert float(_kpi(kpis, "E16", "pv_density", building_id="B").value) == 20.0
    assert float(_kpi(kpis, "E16", "pv_density", scope="portfolio").value) == 15.0
    # C1, EC1 (currency from the run), EC6 = carbon x price.
    assert float(_kpi(kpis, "C1", "imported", building_id="A").value) == 1.2
    ec1 = _kpi(kpis, "EC1", "net", building_id="B")
    assert float(ec1.value) == pytest.approx(-0.12, rel=1e-12) and ec1.unit == "EUR/m2/yr"
    ec6 = _kpi(kpis, "EC6", "imported", scope="portfolio")
    assert float(ec6.value) == pytest.approx(180 * 0.1, rel=1e-12) and ec6.unit == "EUR/yr"
    # E14 from facts: present facts pass through, absent ones are explicit.
    assert float(_kpi(kpis, "E14", "wall_max", building_id="A").value) == 0.35
    missing = _kpi(kpis, "E14", "roof_mean", building_id="B")
    assert math.isnan(float(missing.value)) and missing.status == "missing_fact"
    assert not ((kpis.kpi_id == "E14") & (kpis.scope == "portfolio")).any()
    # Every row of the WP2 rules is computed, computed rows have KPI rows, and
    # nothing that was not computed has rows.
    computed = coverage[coverage.outcome == "computed"]
    wp2 = {row.key for row in catalogue if row.status == "active" and row.rule_kind in ("intensity", "ratio", "scaled")
           and row.numerator.stream in ("energy.annual", "service.annual", "energy.manifest", "facts")}
    assert wp2 <= set(zip(computed.kpi_id, computed.variant))
    assert set(zip(kpis.kpi_id, kpis.variant)) == set(zip(computed.kpi_id, computed.variant))


def test_dynamic_resolution_rows_are_complete(tmp_path):
    write_run(tmp_path / "run", resolution="dynamic")
    write_facts(tmp_path / "facts")
    _, _, kpis, _, _ = calculate(write_settings(tmp_path))
    assert _kpi(kpis, "E9", "pv_self_consumption", building_id="B").status == "complete"
    assert set(kpis[kpis.kpi_id == "R4"].status) == {"complete"}


def test_missing_inputs_are_reported_not_hidden(synthetic):
    _, _, kpis, coverage, _ = calculate(write_settings(synthetic, carbon_price_per_kgCO2e=None))
    row = coverage[(coverage.kpi_id == "EC6")].iloc[0]
    assert row.outcome == "missing_stream" and "carbon_price_per_kgCO2e" in row.reason
    assert not (kpis.kpi_id == "EC6").any()
    sources = dict(facts=None, energy_runs=[dict(run_id="base", scenario_id="baseline",
                                                 results=str(synthetic / "run"), model="Monthly_SS",
                                                 representations=["native_single_zone"])])
    _, _, kpis, coverage, _ = calculate(write_settings(synthetic, sources=sources))
    outcomes = dict(zip(coverage.kpi_id + ":" + coverage.variant, coverage.outcome))
    assert outcomes["E1:imported_carriers"] == "missing_stream" and outcomes["E14:wall_mean"] == "missing_stream"
    assert outcomes["E9:pv_self_consumption"] == "computed"
    _, _, kpis, coverage, _ = calculate(write_settings(synthetic, select=["E1", "E13:total"]))
    outcomes = dict(zip(coverage.kpi_id + ":" + coverage.variant, coverage.outcome))
    assert outcomes["E1:imported_carriers"] == "computed" and outcomes["E13:total"] == "computed"
    assert outcomes["E13:renewable"] == "not_selected" and outcomes["E7:towt"] == "future_release"
    assert set(kpis.kpi_id) == {"E1", "E13"}


def test_sources_must_describe_the_same_buildings(tmp_path):
    write_run(tmp_path / "run", geometry="other")
    write_facts(tmp_path / "facts")
    with pytest.raises(ValueError, match="geometry"):
        calculate(write_settings(tmp_path))


@pytest.mark.parametrize("months, message", [(MONTHS[:11], "12 months")])
def test_incomplete_energy_run_is_rejected(tmp_path, months, message):
    write_run(tmp_path / "run", months=months)
    write_facts(tmp_path / "facts")
    with pytest.raises(ValueError, match=message):
        calculate(write_settings(tmp_path))


def test_run_with_wrong_selection_or_status_is_rejected(synthetic):
    manifest = json.loads((synthetic / "run" / "manifest.json").read_text())
    manifest["status"] = "running"
    (synthetic / "run" / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="complete"):
        calculate(write_settings(synthetic))
    manifest["status"] = "complete"
    (synthetic / "run" / "manifest.json").write_text(json.dumps(manifest))
    run = dict(run_id="base", scenario_id="baseline", results=str(synthetic / "run"), model="Dynamic_RC 5R1C",
               representations=["native_single_zone"])
    with pytest.raises(ValueError, match="no case"):
        calculate(write_settings(synthetic, sources=dict(facts=str(synthetic / "facts" / "building_facts.csv"),
                                                         energy_runs=[run])))


def test_command_writes_tables_and_provenance(synthetic, capsys):
    settings = write_settings(synthetic)
    out = synthetic / "out"
    kpi_main(["--settings", str(settings), "--output", str(out)])
    capsys.readouterr()
    kpis = pd.read_csv(out / "kpis.csv", dtype=str, keep_default_na=False)
    assert list(kpis.columns) == list(KPI_COLUMNS)
    assert kpis.loc[(kpis.kpi_id == "E9") & (kpis.building_id == "A"), "value"].tolist() == [""]
    coverage = pd.read_csv(out / "coverage.csv", dtype=str, keep_default_na=False)
    assert len(coverage) == len(load_catalogue(CATALOGUE))
    record = json.loads((out / "postprocessing.json").read_text(encoding="utf-8"))
    assert record["status"] == "complete" and str(CATALOGUE.resolve()) in record["source_hashes"]
    assert any(path.endswith("energy_monthly.csv") for path in record["source_hashes"])
    assert "engine.py" in record["code_hashes"] and record["rows"] == len(kpis)
    assert json.loads((out / "settings.json").read_text(encoding="utf-8"))["settings_id"] == "test"
    with pytest.raises(FileExistsError):
        run_kpis(settings, out)


# --- equivalence with scripts/postprocess_energy.py on a real run ---------

@pytest.fixture(scope="module")
def monthly_run(tmp_path_factory):
    from dt_prototype.common.building_facts import write_building_facts
    from dt_prototype.Energy_carriers.workflow import run_project

    base = tmp_path_factory.mktemp("kpi_real")
    run_project(ROOT / "configs/example.json", ROOT / "configs/energy_example.json", base / "energy",
                engine="Monthly_SS", diagnostics="core")
    write_building_facts(ROOT / "configs/example.json", base / "facts")
    return base


def test_dt_kpi_reproduces_postprocess_energy(monthly_run, tmp_path):
    from scripts.postprocess_energy import postprocess

    criteria = json.loads((ROOT / "configs/postprocess_example.json").read_text(encoding="utf-8"))
    criteria["floor_areas"] = str(ROOT / "data/examples/kpi_floor_areas.csv")
    criteria["runs"][0]["results"] = str(monthly_run / "energy")
    criteria_path = tmp_path / "criteria.json"
    criteria_path.write_text(json.dumps(criteria), encoding="utf-8")
    reference = pd.read_csv(postprocess(criteria_path, tmp_path / "reference") / "kpis.csv",
                            dtype={"building_id": str, "year": str}, keep_default_na=False)
    catalogue = _catalogue_file(tmp_path, [
        _line(kpi_id="grid_import", variant="annual", unit="kWh", rule_kind="scaled", denominator="",
              params='{"boundary_id":"electricity_grid_import"}'),
        _line(kpi_id="grid_import_intensity", variant="annual", unit="kWh/m2",
              params='{"boundary_id":"electricity_grid_import"}'),
    ])
    settings = dict(schema_version="1.0", settings_id="equivalence", catalogue=str(catalogue),
                    area_basis="net_conditioned_area_m2",
                    sources=dict(facts=str(monthly_run / "facts" / "building_facts.csv"),
                                 energy_runs=[dict(run_id="baseline", scenario_id="baseline",
                                                   results=str(monthly_run / "energy"), model="Monthly_SS",
                                                   representations=["native_single_zone",
                                                                    "sum_of_independent_zones"])]))
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    _, _, kpis, _, _ = calculate(path)
    keys = ["kpi_id", "scope", "building_id", "model", "representation", "resolution", "boundary_id"]
    new = kpis.assign(year=kpis.period).set_index(keys + ["year"]).sort_index()
    old = reference.set_index(keys + ["year"]).sort_index()
    assert new.index.equals(old.index) and len(old) == 12
    np.testing.assert_allclose(new.value.astype(float), old.value.astype(float), rtol=1e-12, atol=0)
    assert (new.unit == old.unit).all()


def test_real_run_covers_every_catalogue_row(monthly_run, tmp_path):
    settings = dict(schema_version="1.0", settings_id="real", catalogue=str(CATALOGUE),
                    area_basis="net_conditioned_area_m2", carbon_price_per_kgCO2e=0.08,
                    sources=dict(facts=str(monthly_run / "facts" / "building_facts.csv"),
                                 energy_runs=[dict(run_id="baseline", scenario_id="baseline",
                                                   results=str(monthly_run / "energy"), model="Monthly_SS",
                                                   representations=["native_single_zone",
                                                                    "sum_of_independent_zones"])]))
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    _, catalogue, kpis, coverage, _ = calculate(path)
    assert len(coverage) == len(catalogue) >= 70
    assert set(coverage[coverage.outcome == "computed"].kpi_id) >= {
        "E1", "E9", "E13", "E14", "E15", "E16", "C1", "EC1", "EC6", "R4"}
    e9 = kpis[(kpis.kpi_id == "E9") & kpis.value.notna()]
    assert set(e9.status) == {"assumed_monthly_factor"}
    assert set(kpis[kpis.scope == "building"].building_id) == {"1", "18", "19", "20", "21"}


# --- scripts: independent recomputation and catalogue comparison ----------

def test_independent_recomputation_agrees_and_detects_a_change(monthly_run, tmp_path):
    from scripts.verify_kpis import verify

    settings = dict(schema_version="1.0", settings_id="verify", catalogue=str(CATALOGUE),
                    area_basis="net_conditioned_area_m2", carbon_price_per_kgCO2e=0.08,
                    sources=dict(facts=str(monthly_run / "facts" / "building_facts.csv"),
                                 energy_runs=[dict(run_id="baseline", scenario_id="baseline",
                                                   results=str(monthly_run / "energy"), model="Monthly_SS",
                                                   representations=["native_single_zone",
                                                                    "sum_of_independent_zones"])]))
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    out = run_kpis(path, tmp_path / "kpis")
    report = verify(path, out)
    assert report["status"] == "passed" and report["rows_compared"] > 100
    assert report["max_relative_difference"] < 1e-12
    assert not report["missing_rows"] and not report["unexpected_rows"]
    table = pd.read_csv(out / "kpis.csv", dtype=str, keep_default_na=False)
    index = table.index[(table.kpi_id == "E1") & (table.scope == "portfolio")][0]
    table.loc[index, "value"] = repr(float(table.loc[index, "value"]) * (1 + 1e-6))
    table.to_csv(out / "kpis.csv", index=False)
    changed = verify(path, out)
    assert changed["status"] == "failed" and changed["values_outside_tolerance"] == 1


def test_catalogue_comparison_reports_differences(tmp_path):
    import openpyxl
    from scripts.check_kpi_catalogue import compare, read_synoptic

    frame = pd.read_csv(CATALOGUE, dtype=str, keep_default_na=False).drop_duplicates("kpi_id")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Synoptic_All_KPIs"
    sheet.append(["Synoptic view"])
    sheet.append(["Indicator family prefix", "Indicator family", "Code", "KPI", "Unit"])
    for row in frame.itertuples():
        sheet.append([row.kpi_id[:1], row.family, row.kpi_id, row.name, row.unit])
    sheet.append([None, None, None, None, None])
    sheet.append(["Notes", None, "not a code", None, None])
    workbook = tmp_path / "synoptic.xlsx"
    book.save(workbook)
    synoptic = read_synoptic(workbook)
    assert len(synoptic) == 70
    assert compare(CATALOGUE, synoptic)["status"] == "identical"
    synoptic["E1"]["name"] = "Energy Use Intensity"
    del synoptic["SA5"]
    synoptic["X9"] = dict(name="New", family="New")
    report = compare(CATALOGUE, synoptic)
    assert report["status"] == "different"
    assert report["only_in_catalogue"] == ["SA5"] and report["only_in_synoptic"] == ["X9"]
    assert report["name_differences"] == [dict(code="E1", repository="Energy Use Intensity (EUI)",
                                               synoptic="Energy Use Intensity")]
