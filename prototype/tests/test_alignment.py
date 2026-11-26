"""WP10: alignment of a forward run with measured energy, the gap KPIs (E11, C5, E4) and recipe stages."""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.preprocessing import measured_weather as mw
from dt_prototype.Energy_carriers.cli import main as energy_main
from dt_prototype.postprocessing import alignment as al
from dt_prototype.postprocessing.cli import main as kpi_main
from dt_prototype.recipe import run_recipe
from scripts.compare_runs import compare_runs

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "configs" / "example.json"
ENERGY = ROOT / "configs" / "energy_example.json"
CATALOGUE = ROOT / "configs" / "kpi_catalogue.csv"
VENICE = ROOT / "data" / "examples" / "ITA_Venezia-Tessera.161050_IGDG.epw"
MODEL, REPRESENTATION = "Monthly_SS", "native_single_zone"
FACTORS = {"electricity": 0.25, "natural_gas": 0.2}  # configs/energy_example.json
SCALE = {"electricity": 0.9, "natural_gas": 1.2}  # measured = scale x simulated


@pytest.fixture(scope="module")
def forward(tmp_path_factory):
    folder = tmp_path_factory.mktemp("forward") / "run"
    energy_main(["--config", str(PROJECT), "--energy-config", str(ENERGY), "--engine", MODEL, "--diagnostics", "core",
                 "--output", str(folder)])
    monthly = pd.read_csv(folder / "energy_monthly.csv", dtype={"building_id": str})
    monthly = monthly[(monthly.model == MODEL) & (monthly.representation == REPRESENTATION)]
    return folder, monthly.sort_values(["building_id", "period_id"])


def series_meta(building, carrier, **extra):
    boundary = {"electricity": "electricity_grid_import", "natural_gas": "natural_gas_import"}[carrier]
    return dict(source_type="measured", source_id="synthetic_test_meter", building_id=building, carrier=carrier,
                meter_boundary_id=boundary, **extra)


COLUMN = {"electricity": "grid_import_kWh", "natural_gas": "imported_natural_gas_kWh"}


def monthly_rows(monthly, building, carrier, sid=None, year=None):
    rows = []
    part = monthly[monthly.building_id == building]
    for item in part.itertuples():
        start = pd.Timestamp(item.period_id + "-01")
        if year is not None:
            start = start.replace(year=year)
        end = start + pd.offsets.MonthBegin(1)
        rows.append(dict(series_id=sid or f"{building}/{carrier}", interval_start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                         interval_end=end.strftime("%Y-%m-%dT%H:%M:%S"),
                         energy_kWh=repr(SCALE[carrier] * getattr(item, COLUMN[carrier]))))
    return rows


def write_case(folder: Path, forward_folder: Path, rows, series, clock=None, **run) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(folder / "observations.csv", index=False)
    config = dict(schema_version="1.0", alignment_id="gap2023",
                  energy_run=dict(results=str(forward_folder), model=MODEL, representation=REPRESENTATION, **run),
                  measured=dict(observations="observations.csv",
                                clock=clock or {"convention": "standard", "timezone": "Etc/GMT-1"}, series=series))
    path = folder / "align.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def kpis_for(folder: Path, alignment: Path, select=("E4", "E11", "C5")) -> pd.DataFrame:
    settings = dict(schema_version="1.0", settings_id="gap", catalogue=str(CATALOGUE), select=list(select),
                    area_basis="net_conditioned_area_m2", sources=dict(alignments=[dict(run_id="gap",
                                                                                         results=str(alignment))]))
    (folder / "kpi.json").write_text(json.dumps(settings), encoding="utf-8")
    kpi_main(["--settings", str(folder / "kpi.json"), "--output", str(folder / "kpi")])
    return pd.read_csv(folder / "kpi" / "kpis.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def two_meters(tmp_path_factory, forward):
    folder, monthly = forward
    building = monthly.building_id.iloc[0]
    case = tmp_path_factory.mktemp("two_meters")
    rows = monthly_rows(monthly, building, "electricity") + monthly_rows(monthly, building, "natural_gas")
    series = {f"{building}/electricity": series_meta(building, "electricity"),
              f"{building}/natural_gas": series_meta(building, "natural_gas")}
    out = al.write_alignment(write_case(case, folder, rows, series), case / "aligned")
    return dict(case=case, out=out, building=building, monthly=monthly[monthly.building_id == building],
                kpis=kpis_for(case, out))


def value(kpis, kpi_id, variant, boundary=None):
    part = kpis[(kpis.kpi_id == kpi_id) & (kpis.variant == variant)]
    if boundary is not None:
        part = part[part.boundary_id == boundary]
    assert len(part) == 1, part
    return part.iloc[0]


def test_aligned_table_joins_each_month_on_the_same_boundary(two_meters):
    table = pd.read_csv(two_meters["out"] / al.FILE, dtype=str, keep_default_na=False)
    assert tuple(table.columns) == al.ALIGNED_COLUMNS and len(table) == 24
    assert set(table.aligned) == {"true"}
    gas = table[table.carrier == "natural_gas"]
    assert set(gas.simulated_column) == {"imported_natural_gas_kWh"}
    np.testing.assert_allclose(gas.measured_kWh.astype(float), 1.2 * gas.simulated_kWh.astype(float), rtol=1e-12)
    manifest = json.loads((two_meters["out"] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete" and manifest["aligned_months"] == 24
    assert manifest["carbon_factors_kgCO2e_per_kWh"]["natural_gas"] == FACTORS["natural_gas"]


def test_energy_gap_equals_the_hand_calculation(two_meters):
    kpis, monthly = two_meters["kpis"], two_meters["monthly"]
    for carrier, boundary in (("electricity", "electricity|electricity_grid_import"),
                              ("natural_gas", "natural_gas|natural_gas_import")):
        simulated = monthly[COLUMN[carrier]].sum()
        expected = (simulated - SCALE[carrier] * simulated) / simulated * 100
        row = value(kpis, "E11", "annual_eui", boundary)
        assert float(row.value) == pytest.approx(expected, rel=1e-12)
        assert (row.basis, row.status, row.coverage, row.period, row.source_run_id) == (
            "measured", "complete", "1.0", "2023", "gap")


def test_carbon_gap_combines_the_import_carriers_at_their_factors(two_meters):
    monthly = two_meters["monthly"]
    simulated = sum(FACTORS[c] * monthly[COLUMN[c]].sum() for c in FACTORS)
    measured = sum(FACTORS[c] * SCALE[c] * monthly[COLUMN[c]].sum() for c in FACTORS)
    row = value(two_meters["kpis"], "C5", "annual")
    assert float(row.value) == pytest.approx((simulated - measured) / simulated * 100, rel=1e-12)
    assert row.boundary_id == "electricity|electricity_grid_import+natural_gas|natural_gas_import"


def test_cv_rmse_and_nmbe_follow_guideline_14_with_p_equal_one(two_meters):
    monthly = two_meters["monthly"]
    for carrier in FACTORS:
        s = monthly[COLUMN[carrier]].to_numpy()
        m = SCALE[carrier] * s
        cv = math.sqrt(((m - s) ** 2).sum() / (12 - 1)) / m.mean() * 100
        nmbe = (m - s).sum() / ((12 - 1) * m.mean()) * 100
        boundary = f"{carrier}|{series_meta('x', carrier)['meter_boundary_id']}"
        assert float(value(two_meters["kpis"], "E4", "forward_vs_measured", boundary).value) == pytest.approx(cv)
        assert float(value(two_meters["kpis"], "E4", "forward_vs_measured_nmbe", boundary).value) == pytest.approx(nmbe)
    # NMBE sign: measured below simulated gives a negative value (residual = measured - simulated).
    assert float(value(two_meters["kpis"], "E4", "forward_vs_measured_nmbe",
                       "electricity|electricity_grid_import").value) < 0


def test_hourly_measured_data_and_an_incomplete_month(tmp_path, forward):
    folder, monthly = forward
    building = monthly.building_id.iloc[0]
    rows = monthly_rows(monthly, building, "electricity")
    january = float(rows[0]["energy_kWh"])
    hours = pd.date_range("2023-01-01 00:00", "2023-02-01 00:00", freq="h")
    hourly = [dict(series_id=f"{building}/electricity", interval_start=a.strftime("%Y-%m-%dT%H:%M:%S"),
                   interval_end=b.strftime("%Y-%m-%dT%H:%M:%S"), energy_kWh=repr(january / 744), quality="valid")
              for a, b in zip(hours[:-1], hours[1:])]
    hourly[100]["quality"], hourly[100]["energy_kWh"] = "missing", ""
    others = [dict(row, quality="valid") for row in rows[1:]]
    series = {f"{building}/electricity": series_meta(building, "electricity")}
    out = al.write_alignment(write_case(tmp_path, folder, hourly + others, series), tmp_path / "aligned")
    table = pd.read_csv(out / al.FILE, dtype=str, keep_default_na=False)
    first = table.iloc[0]
    assert (first.period, first.aligned, float(first.measured_hours), float(first.month_hours)) == ("2023-01", "false",
                                                                                                    743.0, 744.0)
    kpis = kpis_for(tmp_path, out, select=("E11",))
    row = value(kpis, "E11", "annual_eui")
    assert row.status == "partial_year" and float(row.coverage) == pytest.approx(11 / 12)
    part = monthly[monthly.building_id == building].iloc[1:]
    assert float(row.value) == pytest.approx(10.0, rel=1e-9) and len(part) == 11


def test_civil_clock_months_and_offsets_are_recorded(tmp_path, forward):
    folder, monthly = forward
    building = monthly.building_id.iloc[0]
    series = {f"{building}/electricity": series_meta(building, "electricity")}
    out = al.write_alignment(write_case(tmp_path, folder, monthly_rows(monthly, building, "electricity"), series,
                                        clock={"convention": "civil", "timezone": "Europe/Rome"}), tmp_path / "aligned")
    table = pd.read_csv(out / al.FILE, dtype=str, keep_default_na=False)
    hours = dict(zip(table.period, table.month_hours.astype(float)))
    assert hours["2023-03"] == 743.0 and hours["2023-10"] == 745.0 and set(table.aligned) == {"true"}
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["clock_utc_offsets_h"] == [1.0, 2.0]


@pytest.fixture()
def case(tmp_path, forward):
    folder, monthly = forward
    building = monthly.building_id.iloc[0]
    return dict(tmp=tmp_path, folder=folder, monthly=monthly, building=building,
                rows=monthly_rows(monthly, building, "electricity"),
                series={f"{building}/electricity": series_meta(building, "electricity")})


def _refused(case, message, rows=None, series=None, **run):
    path = write_case(case["tmp"], case["folder"], case["rows"] if rows is None else rows,
                      case["series"] if series is None else series, **run)
    with pytest.raises(ValueError, match=message):
        al.write_alignment(path, case["tmp"] / "aligned")
    assert not (case["tmp"] / "aligned").exists()


def test_useful_demand_against_a_meter_is_refused(case):
    sid = next(iter(case["series"]))
    gas = {sid: series_meta(case["building"], "natural_gas", simulated_column="zone_heating_kWh")}
    _refused(case, "useful demand", series=gas)


@pytest.mark.parametrize("meta, message", [
    (dict(simulated_column="grid_export_kWh"), "is not the electricity\\|electricity_grid_import"),
    (dict(meter_boundary_id="electricity_submeter_hvac"), "no simulated column"),
    (dict(source_type="estimated"), "source_type"),
    (dict(building_id="no-such-building"), "is not in the energy run"),
])
def test_series_metadata_is_checked(case, meta, message):
    sid = next(iter(case["series"]))
    _refused(case, message, series={sid: dict(case["series"][sid], **meta)})


def test_second_series_on_the_same_boundary_is_refused(case):
    sid = next(iter(case["series"]))
    rows = case["rows"] + [dict(row, series_id="copy") for row in case["rows"]]
    _refused(case, "a second series", rows=rows, series={**case["series"], "copy": case["series"][sid]})


@pytest.mark.parametrize("change, message", [
    (lambda rows: [dict(rows[0], interval_end="2023-02-15T00:00:00")] + rows[1:], "crosses a month boundary"),
    (lambda rows: [dict(row, interval_start=row["interval_start"].replace("2023", "2022"),
                        interval_end=row["interval_end"].replace("2023", "2022").replace("2024", "2023"))
                   for row in rows], "cover no month of the simulated year"),
    (lambda rows: [dict(rows[0], energy_kWh="")] + rows[1:], "a valid interval needs energy_kWh"),
    (lambda rows: rows + [dict(rows[0], series_id="unknown")], "series without metadata"),
    (lambda rows: [dict(row, extra="x") for row in rows], "unknown columns"),
    (lambda rows: rows + [dict(rows[0], interval_start="2023-01-10T00:00:00")], "overlapping"),
    (lambda rows: [dict(rows[0], energy_kWh="-1")] + rows[1:], "non-negative"),
])
def test_measured_intervals_are_checked(case, change, message):
    _refused(case, message, rows=change([dict(row) for row in case["rows"]]))


def test_incomplete_energy_run_is_refused(case):
    broken = case["tmp"] / "broken_run"
    shutil.copytree(case["folder"], broken)
    manifest = json.loads((broken / "manifest.json").read_text(encoding="utf-8"))
    manifest["status"] = "failed"
    (broken / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    path = write_case(case["tmp"], broken, case["rows"], case["series"])
    with pytest.raises(ValueError, match="not complete"):
        al.write_alignment(path, case["tmp"] / "aligned")


def test_alignment_configuration_is_strict(case):
    path = write_case(case["tmp"], case["folder"], case["rows"], case["series"])
    data = json.loads(path.read_text(encoding="utf-8"))
    for change, message in ((dict(extra=1), "unknown fields"), (dict(schema_version="0.9"), "schema_version"),
                            (dict(alignment_id="a b"), "run_id"),
                            (dict(energy_run=dict(data["energy_run"], model=None)), "non-empty text")):
        path.write_text(json.dumps(dict(data, **change)), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            al.load_config(path)


def test_kpi_layer_checks_the_alignment_folder(tmp_path, two_meters):
    copy = tmp_path / "aligned"
    shutil.copytree(two_meters["out"], copy)
    with (copy / al.FILE).open("a", encoding="utf-8") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="differs from the hash"):
        kpis_for(tmp_path, copy)
    settings = dict(schema_version="1.0", settings_id="gap", catalogue=str(CATALOGUE), select=["E11"],
                    area_basis="net_conditioned_area_m2", sources=dict(alignments=[dict(run_id="gap")]))
    (tmp_path / "bad.json").write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ValueError, match="run_id and results"):
        kpi_main(["--settings", str(tmp_path / "bad.json"), "--output", str(tmp_path / "bad")])


def test_without_alignments_the_gap_rows_are_missing_streams(tmp_path):
    settings = dict(schema_version="1.0", settings_id="none", catalogue=str(CATALOGUE), select=["E11", "C5"],
                    area_basis="net_conditioned_area_m2", sources={})
    (tmp_path / "s.json").write_text(json.dumps(settings), encoding="utf-8")
    kpi_main(["--settings", str(tmp_path / "s.json"), "--output", str(tmp_path / "out")])
    coverage = pd.read_csv(tmp_path / "out" / "coverage.csv", keep_default_na=False)
    rows = coverage[coverage.kpi_id.isin(["E11", "C5"])]
    assert set(rows.outcome) == {"missing_stream"} and set(rows.reason) == {"no alignments in sources.alignments"}


def test_calibration_metrics_need_more_months_than_parameters():
    assert math.isnan(al.calibration_metrics([10.0], [9.0])["cv_rmse"])
    result = al.calibration_metrics([10.0, 12.0], [9.0, 12.0])
    assert result["cv_rmse"] == pytest.approx(math.sqrt(1.0 / 1) / 11.0 * 100)
    assert result["nmbe"] == pytest.approx(1.0 / (1 * 11.0) * 100)


# ------------------------------------------------------------------------------------------- #
# Recipe: weather -> energy -> align -> kpi
# ------------------------------------------------------------------------------------------- #
def test_measured_year_recipe_runs_weather_energy_align_and_kpi(tmp_path, forward):
    folder, monthly = forward
    building = monthly.building_id.iloc[0]
    mw.epw_to_measured(VENICE, 2023).to_csv(tmp_path / "station.csv", index=False)
    (tmp_path / "weather.json").write_text(json.dumps(dict(
        schema_version="1.0", measured_csv="station.csv", base_epw=str(VENICE), year=2023,
        clock={"convention": "standard", "timezone": "Etc/GMT-1"}, max_gap_hours=0)), encoding="utf-8")
    align_config = write_case(tmp_path, Path("placeholder"), monthly_rows(monthly, building, "electricity"),
                              {f"{building}/electricity": series_meta(building, "electricity")})
    (tmp_path / "kpi.json").write_text(json.dumps(dict(
        schema_version="1.0", settings_id="recipe_gap", catalogue=str(CATALOGUE), select=["E4", "E11"],
        area_basis="net_conditioned_area_m2", sources=dict(alignments=[dict(run_id="gap", results="x")]))),
        encoding="utf-8")
    recipe = dict(schema_version="1.0", recipe_id="measured_year", stages=[
        dict(id="weather", type="weather", config="weather.json"),
        dict(id="forward", type="energy", config=str(PROJECT), energy_config=str(ENERGY), engine=MODEL,
             diagnostics="core", bind={"inputs.weather_epw": "@weather/weather.epw"}),
        dict(id="align", type="align", config=align_config.name, bind={"energy_run.results": "@forward"}),
        dict(id="kpi", type="kpi", settings="kpi.json", bind={"sources.alignments.0.results": "@align"})])
    (tmp_path / "recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    out = run_recipe(tmp_path / "recipe.json", tmp_path / "run")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete", [s.get("error") for s in manifest["stages"]]
    project = json.loads((out / "_recipe" / "forward.json").read_text(encoding="utf-8"))
    assert project["inputs"]["weather_epw"] == str(out / "weather" / "weather.epw")
    assert Path(project["inputs"]["geometry"]) == (PROJECT.parent / "../data/examples/example_district.geojson").resolve()
    # The round-tripped station year reproduces the forward run on the original weather file.
    assert compare_runs(folder, out / "forward")["status"] == "identical"
    kpis = pd.read_csv(out / "kpi" / "kpis.csv", dtype=str, keep_default_na=False)
    assert float(value(kpis, "E11", "annual_eui").value) == pytest.approx(10.0, rel=1e-9)
