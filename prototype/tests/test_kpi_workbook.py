"""WP4: KPI input workbook compiled to the CSV contracts."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pandas as pd
import pytest

openpyxl = pytest.importorskip("openpyxl")

from dt_prototype.postprocessing.streams import read_recorded, read_reference_areas, read_targets  # noqa: E402
from dt_prototype.postprocessing.workbook import (COMFORT, TABLES, WorkbookError, compile_workbook,  # noqa: E402
                                                 main, read_workbook)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "data" / "examples" / "KPI_inputs.xlsx"


def _copy(tmp_path) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "inputs.xlsx"
    target.write_bytes(EXAMPLE.read_bytes())
    return target


def _edit(path: Path, sheet: str, cell: str, value) -> Path:
    book = openpyxl.load_workbook(path)
    book[sheet][cell] = value
    book.save(path)
    return path


def test_example_workbook_round_trips_to_the_hand_written_files(tmp_path):
    out = compile_workbook(EXAMPLE, tmp_path / "out")
    pairs = [(read_recorded, "recorded_kpis.csv", ROOT / "configs" / "recorded_kpis_example.csv"),
             (read_targets, "targets.csv", ROOT / "configs" / "targets_spheere.csv"),
             (read_reference_areas, "reference_areas.csv", ROOT / "data" / "examples" / "reference_areas_example.csv")]
    for reader, compiled, example in pairs:
        pd.testing.assert_frame_equal(reader(out / compiled), reader(example), check_exact=True)
    scenarios = pd.read_csv(out / "scenarios.csv", dtype=str, keep_default_na=False)
    expected = pd.read_csv(ROOT / "data" / "examples" / "scenarios_example.csv", dtype=str, keep_default_na=False)
    pd.testing.assert_frame_equal(scenarios, expected)
    assert json.loads((out / "comfort.json").read_text()) == json.loads(
        (ROOT / "data" / "examples" / "comfort_example.json").read_text())
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["status"] == "complete" and manifest["empty_tables"] == ["Sensors", "Meters"]
    assert not (out / "sensors.csv").exists()


def test_template_headers_and_fields_come_from_the_definitions():
    book = openpyxl.load_workbook(EXAMPLE, read_only=True)
    for name, (_, columns) in TABLES.items():
        header = [c.value for c in next(book[name].iter_rows(max_row=1))]
        assert header[:len(columns)] == [c.key for c in columns]
    fields = [tuple(r) for r in book["Fields"].iter_rows(min_row=2, values_only=True)]
    assert len(fields) == sum(len(c) for _, c in TABLES.values()) + len(COMFORT)
    assert ("Targets", "comparator", "choice", "yes", "<|<=|>|>=|between") == fields[
        [f[:2] for f in fields].index(("Targets", "comparator"))][:5]


def test_formula_cell_is_rejected(tmp_path):
    path = _edit(_copy(tmp_path), "Targets", "E2", "=0.1+0.1")
    with pytest.raises(WorkbookError, match="formula"):
        read_workbook(path)


def test_renamed_or_extra_column_is_rejected(tmp_path):
    path = _edit(_copy(tmp_path), "Recorded_KPIs", "A1", "kpi")
    with pytest.raises(WorkbookError, match="headers"):
        read_workbook(path)
    path = _edit(_copy(tmp_path / "b"), "Recorded_KPIs", "M1", "comment")
    with pytest.raises(WorkbookError, match="headers"):
        read_workbook(path)
    path = _edit(_copy(tmp_path / "c"), "Recorded_KPIs", "M2", "stray")
    with pytest.raises(WorkbookError, match="outside the table"):
        read_workbook(path)


@pytest.mark.parametrize("sheet, cell, value, message", [
    ("Recorded_KPIs", "C2", 1, "text cell"),
    ("Recorded_KPIs", "F2", "high", "finite number"),
    ("Recorded_KPIs", "L2", "maybe", "one of"),
    ("Recorded_KPIs", "K2", "15/11/2026", "date"),
    ("Recorded_KPIs", "I2", None, "required"),
    ("Targets", "C2", "room", "one of"),
])
def test_invalid_cells_are_rejected(tmp_path, sheet, cell, value, message):
    with pytest.raises(WorkbookError, match=message):
        read_workbook(_edit(_copy(tmp_path), sheet, cell, value))


def test_compiled_tables_pass_the_dt_kpi_checks(tmp_path):
    path = _edit(_copy(tmp_path), "Targets", "F2", 1.0)  # value_high on a "<" target
    with pytest.raises(ValueError, match="value_high"):
        compile_workbook(path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_duplicate_identifiers_and_comfort_errors_are_rejected(tmp_path):
    path = _copy(tmp_path)
    book = openpyxl.load_workbook(path)
    book["Scenarios"]["A3"] = "baseline"
    book.save(path)
    with pytest.raises(WorkbookError, match="duplicate"):
        compile_workbook(path, tmp_path / "out")
    path = _copy(tmp_path / "b")
    book = openpyxl.load_workbook(path)
    sheet = book["Comfort"]
    for row in sheet.iter_rows(min_row=2):
        if row[0].value == "pmv_low":
            row[1].value = 0.5
    book.save(path)
    with pytest.raises(WorkbookError, match="pmv_low"):
        compile_workbook(path, tmp_path / "out_b")


def test_sensor_and_meter_rows_compile(tmp_path):
    path = _copy(tmp_path)
    book = openpyxl.load_workbook(path)
    book["Sensors"].append(["s1", "1", "single", "air_temperature_C", "C", "Europe/Rome", "s1.csv"])
    book["Meters"].append(["m1", "1", "electricity", "electricity_grid_import", "kWh", "Europe/Rome", "m1.csv"])
    book.save(path)
    out = compile_workbook(path, tmp_path / "out")
    sensors = pd.read_csv(out / "sensors.csv", dtype=str, keep_default_na=False)
    assert sensors.to_dict("records") == [dict(series_id="s1", building_id="1", zone_id="single",
                                               quantity="air_temperature_C", unit="C", timezone="Europe/Rome",
                                               file="s1.csv")]
    assert (out / "meters.csv").exists()


def test_command_refuses_existing_output_and_reports_missing_openpyxl(tmp_path, monkeypatch, capsys):
    main(["--workbook", str(EXAMPLE), "--output", str(tmp_path / "out")])
    capsys.readouterr()
    with pytest.raises(FileExistsError):
        main(["--workbook", str(EXAMPLE), "--output", str(tmp_path / "out")])
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    with pytest.raises(WorkbookError, match=r"dt-prototype\[kpi-inputs\]"):
        read_workbook(EXAMPLE)


# --- reference areas in dt-kpi ---------------------------------------------------

def _area_case(tmp_path, area_b=300.0):
    from tests.test_kpi_layer import write_facts, write_run, write_settings
    write_run(tmp_path / "run")
    write_facts(tmp_path / "facts")
    path = tmp_path / "areas.csv"
    pd.DataFrame(dict(building_id=["A", "B"], net_conditioned_area_m2=[100.0, area_b], source="survey",
                      note="")).to_csv(path, index=False)
    return write_settings, path


def test_reference_areas_alone_feed_intensities_but_not_envelope_facts(tmp_path):
    from dt_prototype.postprocessing.engine import calculate
    write_settings, areas = _area_case(tmp_path)
    settings = write_settings(tmp_path, sources=dict(
        reference_areas=str(areas), energy_runs=[dict(run_id="base", scenario_id="baseline",
                                                      results=str(tmp_path / "run"), model="Monthly_SS",
                                                      representations=["native_single_zone"])]))
    _, _, kpis, coverage, _ = calculate(settings)
    e1 = kpis[(kpis.kpi_id == "E1") & (kpis.variant == "imported_carriers") & (kpis.building_id == "A")]
    assert float(e1.value.iloc[0]) == 12.0
    row = coverage[(coverage.kpi_id == "E14") & (coverage.variant == "wall_mean")].iloc[0]
    assert row.outcome == "missing_stream" and "areas only" in row.reason


def test_reference_areas_must_agree_with_the_facts(tmp_path):
    from dt_prototype.postprocessing.engine import calculate
    write_settings, areas = _area_case(tmp_path, area_b=310.0)
    sources = dict(facts=str(tmp_path / "facts" / "building_facts.csv"), reference_areas=str(areas),
                   energy_runs=[dict(run_id="base", scenario_id="baseline", results=str(tmp_path / "run"),
                                     model="Monthly_SS", representations=["native_single_zone"])])
    with pytest.raises(ValueError, match="must agree"):
        calculate(write_settings(tmp_path, sources=sources))
    pd.DataFrame(dict(building_id=["A", "B"], net_conditioned_area_m2=[100.0, 300.0], source="survey",
                      note="")).to_csv(areas, index=False)
    _, _, kpis, _, _ = calculate(write_settings(tmp_path, sources=sources))
    assert (kpis.kpi_id == "E14").any()
