"""WP14: project workbook compiled into the project inputs; the tabular example round trip."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from dt_prototype import project_workbook as pw  # noqa: E402
from dt_prototype.Energy_carriers.cli import main as energy_main  # noqa: E402
from scripts.compare_runs import compare_runs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TABULAR = ROOT / "configs" / "example_tabular.json"
ENERGY = ROOT / "configs" / "energy_example.json"
SHIPPED = ROOT / "data" / "examples" / "Project_inputs.xlsx"
LIBRARIES = {"envelopes.json": ROOT / "data/examples/archetypes.json",
             "schedules.json": ROOT / "data/examples/schedules.json",
             "systems.json": ROOT / "data/examples/systems_templates.json", "energy.json": ENERGY}


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    folder = tmp_path_factory.mktemp("workbook")
    workbook = pw.write_workbook(TABULAR, ENERGY, folder / "Project_inputs.xlsx")
    return dict(folder=folder, workbook=workbook, out=pw.compile_workbook(workbook, folder / "compiled"))


def test_compiled_inputs_equal_the_tabular_example(compiled):
    out = compiled["out"]
    for name, source in LIBRARIES.items():
        assert json.loads((out / name).read_text(encoding="utf-8")) == json.loads(source.read_text(encoding="utf-8"))
        assert json.dumps(json.loads((out / name).read_text(encoding="utf-8"))) == json.dumps(
            json.loads(source.read_text(encoding="utf-8"))), name  # same order and number types
    for name in ("buildings.csv", "zones.csv", "surfaces.csv"):
        original = (ROOT / "data/examples/tabular_geometry" / name).read_bytes().replace(b"\r\n", b"\n")
        assert (out / "geometry" / name).read_bytes() == original, name
    project, source = (json.loads(p.read_text(encoding="utf-8")) for p in (out / "project.json", TABULAR))
    assert {k: v for k, v in project.items() if k != "inputs"} == {k: v for k, v in source.items() if k != "inputs"}
    assert Path(project["inputs"]["weather_epw"]) == (TABULAR.parent / source["inputs"]["weather_epw"]).resolve()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete" and "geometry/surfaces.csv" in manifest["output_hashes"]


def test_compiled_workbook_runs_identical_to_the_tabular_example(tmp_path, compiled):
    out = compiled["out"]
    common = ["--engine", "Monthly_SS", "--diagnostics", "core"]
    energy_main(["--config", str(TABULAR), "--energy-config", str(ENERGY), *common, "--output", str(tmp_path / "tab")])
    energy_main(["--config", str(out / "project.json"), "--energy-config", str(out / "energy.json"), *common,
                 "--output", str(tmp_path / "workbook")])
    report = compare_runs(tmp_path / "tab", tmp_path / "workbook")
    assert report["status"] == "identical" and report["byte_identical_tables"] == report["tables_compared"] > 0


def test_shipped_workbook_is_the_tabular_example(tmp_path):
    out = pw.compile_workbook(SHIPPED, tmp_path / "compiled")
    for name, source in LIBRARIES.items():
        assert json.loads((out / name).read_text(encoding="utf-8")) == json.loads(source.read_text(encoding="utf-8"))
    book = openpyxl.load_workbook(SHIPPED)
    assert book.sheetnames == ["README", *pw.SHEETS]
    paths = [row[0].value for row in book["Project"].iter_rows(min_row=2)]
    assert "dynamic.ideal_load_convective_fraction" in paths  # listed as an optional placeholder


def test_floats_keep_every_digit():
    assert pw.typed("number", 0.23529411764705885, "x") == 0.23529411764705885


@pytest.mark.parametrize("value", [
    {"a": [{"b": 1, "c": [1.5, 2]}, {"b": 2, "c": []}], "d": {"e": None, "f": True, "g": "t"}, "h": {}},
    {"layers": [{"thickness": 0.02}], "absorptance": 0.9, "_source": "x"},
])
def test_flatten_and_unflatten_are_inverse(value):
    rows = pw.flatten(value)
    assert pw.unflatten([(path, pw.typed(kind, cell, path)) for path, kind, cell in rows], "t") == value


def _edit(source: Path, target: Path, sheet: str, change) -> Path:
    shutil.copyfile(source, target)
    book = openpyxl.load_workbook(target)
    change(book[sheet])
    book.save(target)
    return target


def _set(row: int, column: int, value):
    def change(sheet):
        sheet.cell(row=row, column=column).value = value
    return change


def _find(sheet, path):
    return next(row[0].row for row in sheet.iter_rows(min_row=2) if row[0].value == path)


@pytest.mark.parametrize("sheet, edit, message", [
    ("Project", lambda s: setattr(s.cell(row=_find(s, "dynamic.model"), column=2), "value", "colour"), "type must be"),
    ("Project", lambda s: setattr(s.cell(row=_find(s, "inputs.calendar_year"), column=3), "value", 2023.5),
     "integer expected"),
    ("Project", lambda s: setattr(s.cell(row=_find(s, "dynamic.latent"), column=3), "value", "yes"),
     "TRUE or FALSE"),
    ("Project", lambda s: setattr(s.cell(row=_find(s, "operating.heating_season"), column=3), "value", "[288,"),
     "not valid JSON"),
    ("Project", lambda s: setattr(s.cell(row=_find(s, "dynamic.model"), column=3), "value", "=1+1"), "formula"),
    ("Project", lambda s: s.append(["inputs.geometry", "text", "x"]), "written by the compiler"),
    ("Project", lambda s: s.append(["dynamic.model", "text", "7R2C"]), "duplicate path"),
    ("Envelopes", lambda s: setattr(s.cell(row=2, column=2), "value", "ext_wall..layers"), "malformed path"),
    ("Envelopes", lambda s: s.append(["1981-1990", "ext_wall.layers.9.thickness", "number", 0.1]), "consecutive"),
    ("Carriers", lambda s: setattr(s.cell(row=1, column=2), "value", "factor"), "columns must be"),
    ("Systems", lambda s: setattr(s.cell(row=2, column=1), "value", "ventilation_systems"), "group must be"),
])
def test_invalid_workbooks_are_refused(tmp_path, compiled, sheet, edit, message):
    path = _edit(compiled["workbook"], tmp_path / "edited.xlsx", sheet, edit)
    with pytest.raises(pw.WorkbookError, match=message):
        pw.compile_workbook(path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_unknown_sheet_and_physical_checks(tmp_path, compiled):
    def add_sheet(book_path):
        book = openpyxl.load_workbook(book_path)
        book.create_sheet("Notes")
        book.save(book_path)
    path = tmp_path / "notes.xlsx"
    shutil.copyfile(compiled["workbook"], path)
    add_sheet(path)
    with pytest.raises(pw.WorkbookError, match="unknown sheets"):
        pw.compile_workbook(path, tmp_path / "a")
    # A value the project reader refuses is caught when the compiled files are checked.
    bad = _edit(compiled["workbook"], tmp_path / "bad.xlsx", "Project",
                lambda s: setattr(s.cell(row=_find(s, "dynamic.model"), column=3), "value", "9R9C"))
    with pytest.raises(ValueError, match="dynamic.model"):
        pw.compile_workbook(bad, tmp_path / "b")


def test_placeholder_rows_are_left_out_and_can_be_filled(tmp_path, compiled):
    def fill(sheet):
        row = _find(sheet, "dynamic.ideal_load_convective_fraction")
        sheet.cell(row=row, column=2).value = "number"
        sheet.cell(row=row, column=3).value = 1.0
    out = pw.compile_workbook(_edit(compiled["workbook"], tmp_path / "filled.xlsx", "Project", fill), tmp_path / "o")
    assert json.loads((out / "project.json").read_text(encoding="utf-8"))["dynamic"][
        "ideal_load_convective_fraction"] == 1.0
    plain = json.loads((compiled["out"] / "project.json").read_text(encoding="utf-8"))
    assert "ideal_load_convective_fraction" not in plain["dynamic"]


def test_geojson_projects_and_existing_outputs_are_refused(tmp_path, compiled):
    with pytest.raises(pw.WorkbookError, match="only tabular projects"):
        pw.write_workbook(ROOT / "configs" / "example.json", ENERGY, tmp_path / "x.xlsx")
    with pytest.raises(FileExistsError):
        pw.write_workbook(TABULAR, ENERGY, compiled["workbook"])
    with pytest.raises(FileExistsError):
        pw.compile_workbook(compiled["workbook"], compiled["out"])


def test_command_line(tmp_path, capsys):
    assert pw.main(["--from-project", str(TABULAR), "--energy-config", str(ENERGY),
                    "--write-workbook", str(tmp_path / "w.xlsx")]) == 0
    assert pw.main(["--workbook", str(tmp_path / "w.xlsx"), "--output", str(tmp_path / "out")]) == 0
    assert "Project inputs written" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        pw.main(["--workbook", str(tmp_path / "w.xlsx")])
