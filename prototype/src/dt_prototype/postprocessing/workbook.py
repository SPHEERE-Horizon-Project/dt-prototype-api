"""KPI input workbook: Excel entry for the KPI-layer tables, compiled to CSV.

Each table sheet has the CSV column names in row 1 and one record per row from
row 2, so the same table can be served as a web data table. The definitions
below are the single source of the columns: the reader validates against them,
and the template builder (``scripts/build_kpi_input_workbook.py``) writes the
headers and the ``Fields`` sheet from them.

Cells must hold literal values: formulas and error values are rejected, and
so are headers that differ from the template and values in columns to the
right of the table. Identifiers must be text cells (the template formats those
columns as text), so leading zeros survive. A blank row ends nothing; blank
rows are skipped.

``dt-kpi-inputs --workbook <xlsx> --output <new dir>`` writes one CSV per
non-empty table, ``comfort.json`` from the ``Comfort`` sheet and a manifest
with the workbook hash. Recorded KPIs, targets and reference areas are then
checked with the same readers that ``dt-kpi`` uses.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil

SCHEMA_VERSION = "1.0"
SENSOR_QUANTITIES = ("air_temperature_C", "mean_radiant_temperature_C", "relative_humidity_pct", "air_speed_m_s",
                     "co2_ppm", "voc")
CARRIERS = ("electricity", "natural_gas", "district_heat", "other_fuel")


@dataclass(frozen=True)
class Column:
    key: str
    kind: str  # id, text, number, date, choice
    required: bool
    meaning: str
    choices: tuple[str, ...] = ()


def _c(key, kind, required, meaning, choices=()):
    return Column(key, kind, required, meaning, tuple(choices))


TABLES = {
    "Recorded_KPIs": ("recorded_kpis.csv", (
        _c("kpi_id", "id", True, "Catalogue KPI code, e.g. SA1"),
        _c("variant", "id", True, "Catalogue variant of a recorded row, e.g. recorded"),
        _c("building_id", "id", False, "Building; blank for a project or portfolio value"),
        _c("scenario_id", "id", False, "Scenario the value belongs to"),
        _c("period", "text", False, "Year or period label, e.g. 2026"),
        _c("value", "number", True, "Recorded value in the catalogue unit"),
        _c("unit", "text", True, "Must equal the catalogue unit of the row"),
        _c("method", "text", False, "How the value was obtained"),
        _c("source", "text", True, "Who supplied it"),
        _c("evidence", "text", False, "Document or file reference"),
        _c("recorded_on", "date", True, "Date of entry, YYYY-MM-DD"),
        _c("status", "choice", True, "complete or provisional", ("complete", "provisional")),
    )),
    "Targets": ("targets.csv", (
        _c("kpi_id", "id", True, "Catalogue KPI code"),
        _c("variant", "text", True, "Catalogue variant, or <level>:<KPI>:<variant> for a compliance threshold"),
        _c("scope", "choice", True, "building, portfolio or all", ("building", "portfolio", "all")),
        _c("comparator", "choice", True, "<, <=, >, >= or between", ("<", "<=", ">", ">=", "between")),
        _c("value", "number", True, "Threshold, or lower bound for between"),
        _c("value_high", "number", False, "Upper bound; only for between"),
        _c("unit", "text", True, "Must equal the KPI unit"),
        _c("source", "text", False, "Requirement document and row"),
        _c("note", "text", False, "Reading of the requirement"),
    )),
    "Reference_areas": ("reference_areas.csv", (
        _c("building_id", "id", True, "Building"),
        _c("net_conditioned_area_m2", "number", True, "Net conditioned area; must agree with building_facts.csv when both are given"),
        _c("source", "text", True, "Survey, drawing or certificate"),
        _c("note", "text", False, "Free text"),
    )),
    "Scenarios": ("scenarios.csv", (
        _c("scenario_id", "id", True, "Scenario identifier used by energy runs and assessments"),
        _c("description", "text", True, "What the scenario changes"),
        _c("baseline_scenario_id", "id", False, "Scenario it is compared with"),
        _c("note", "text", False, "Free text"),
    )),
    "Sensors": ("sensors.csv", (
        _c("series_id", "id", True, "Unique series identifier"),
        _c("building_id", "id", True, "Building"),
        _c("zone_id", "id", False, "Zone; blank for a building-level series"),
        _c("quantity", "choice", True, "Measured quantity", SENSOR_QUANTITIES),
        _c("unit", "text", True, "Unit of the values"),
        _c("timezone", "text", True, "IANA time zone of the time stamps, e.g. Europe/Rome"),
        _c("file", "text", True, "CSV file with time, value, quality, relative to this table"),
    )),
    "Meters": ("meters.csv", (
        _c("meter_id", "id", True, "Unique meter identifier"),
        _c("building_id", "id", True, "Building"),
        _c("carrier", "choice", True, "Energy carrier", CARRIERS),
        _c("boundary_id", "id", True, "Meter boundary, e.g. electricity_grid_import"),
        _c("unit", "text", True, "Unit of the readings, e.g. kWh"),
        _c("timezone", "text", True, "IANA time zone of the readings"),
        _c("file", "text", True, "CSV file with the readings, relative to this table"),
    )),
}
COMFORT = (
    _c("enabled", "choice", True, "true to compute comfort KPIs", ("true", "false")),
    _c("met", "number", True, "Metabolic rate, met"),
    _c("clo_heating_season", "number", True, "Clothing insulation in the heating season, clo"),
    _c("clo_cooling_season", "number", True, "Clothing insulation in the cooling season, clo"),
    _c("air_speed_m_s", "number", True, "Air speed, m/s"),
    _c("occupied_weekday_start_h", "number", True, "Start of occupied hours on weekdays, h"),
    _c("occupied_weekday_end_h", "number", True, "End of occupied hours on weekdays, h"),
    _c("occupied_weekend_start_h", "number", False, "Start on weekends, h; blank if unoccupied"),
    _c("occupied_weekend_end_h", "number", False, "End on weekends, h; blank if unoccupied"),
    _c("pmv_low", "number", True, "Lower PMV limit of the comfort band"),
    _c("pmv_high", "number", True, "Upper PMV limit of the comfort band"),
    _c("overheating_threshold_C", "number", True, "Operative temperature threshold, C"),
    _c("heating_season_start_day", "number", True, "First day of the heating season (day of year, 1-365)"),
    _c("heating_season_end_day", "number", True, "Last day of the heating season; may wrap past 31 December"),
    _c("contract_band_low_C", "number", False, "Lower limit of a contracted temperature band, C (IEQ7)"),
    _c("contract_band_high_C", "number", False, "Upper limit of a contracted temperature band, C (IEQ7)"),
)
COMFORT_HEADER = ("parameter", "value", "meaning")
OPTIONAL_TABLES = tuple(TABLES)


class WorkbookError(ValueError):
    """The workbook does not follow the template or holds an invalid cell."""


def _openpyxl():
    try:
        import openpyxl
    except ImportError as error:
        raise WorkbookError("Excel KPI inputs need openpyxl; install dt-prototype[kpi-inputs]") from error
    return openpyxl


def _literal(cell, label):
    if getattr(cell, "data_type", None) in {"f", "e"} or (isinstance(cell.value, str) and cell.value.startswith("=")):
        raise WorkbookError(f"{label}: input must be a literal value, not a formula or error")
    value = cell.value
    return value.strip() if isinstance(value, str) else value


def _address(name: str, row: int, column: int) -> str:
    letters, number = "", column
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{name}!{letters}{row}"


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value)


def _value(column: Column, value, label):
    """Validate one cell and return its CSV text."""
    if _blank(value):
        if column.required:
            raise WorkbookError(f"{label}: {column.key} is required")
        return ""
    if column.kind == "id":
        if not isinstance(value, str):
            raise WorkbookError(f"{label}: {column.key} must be a text cell (format the column as text)")
        return value
    if column.kind == "text":
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise WorkbookError(f"{label}: {column.key} must be text")
        return str(value)
    if column.kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise WorkbookError(f"{label}: {column.key} must be a finite number")
        return repr(value)
    if column.kind == "date":
        if isinstance(value, datetime):
            if value.time() != datetime.min.time():
                raise WorkbookError(f"{label}: {column.key} must be a date without time")
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, str):
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                pass
        raise WorkbookError(f"{label}: {column.key} must be a date YYYY-MM-DD")
    if column.kind == "choice":
        text = str(value).lower() if isinstance(value, bool) else str(value)
        if text not in column.choices:
            raise WorkbookError(f"{label}: {column.key} must be one of {list(column.choices)}")
        return text
    raise AssertionError(column.kind)


def _rows(sheet, columns: tuple[Column, ...], name: str) -> list[dict]:
    header = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
    expected = [column.key for column in columns]
    trimmed = list(header)
    while trimmed and _blank(trimmed[-1]):
        trimmed.pop()
    if trimmed != expected:
        raise WorkbookError(f"{name}: headers must be exactly {expected}")
    records = []
    for row_number, cells in enumerate(sheet.iter_rows(min_row=2), start=2):
        values = [_literal(cell, _address(name, row_number, index)) for index, cell in enumerate(cells, start=1)]
        if all(_blank(v) for v in values):
            continue
        if any(not _blank(v) for v in values[len(columns):]):
            raise WorkbookError(f"{name} row {row_number}: value outside the table columns")
        values += [None] * (len(columns) - len(values))
        records.append({column.key: _value(column, value, _address(name, row_number, index))
                        for index, (column, value) in enumerate(zip(columns, values), start=1)})
    return records


def read_workbook(path: str | Path) -> dict:
    """Validated tables ``{sheet: [record]}`` and the comfort block of a KPI input workbook."""
    openpyxl = _openpyxl()
    book = openpyxl.load_workbook(Path(path), read_only=True, data_only=False, keep_links=False)
    try:
        missing = (set(TABLES) | {"Comfort"}) - set(book.sheetnames)
        if missing:
            raise WorkbookError(f"missing sheet(s) {sorted(missing)}")
        tables = {name: _rows(book[name], columns, name) for name, (_, columns) in TABLES.items()}
        comfort_rows = _rows(book["Comfort"], tuple(_c(key, "text", False, "") for key in COMFORT_HEADER), "Comfort")
        definitions = {column.key: column for column in COMFORT}
        comfort = {}
        for index, record in enumerate(comfort_rows, start=2):
            key = record["parameter"]
            if key not in definitions:
                raise WorkbookError(f"Comfort row {index}: unknown parameter {key!r}")
            if key in comfort:
                raise WorkbookError(f"Comfort row {index}: duplicate parameter {key!r}")
            comfort[key] = record["value"]
        return {"tables": tables, "comfort": comfort}
    finally:
        book.close()


def _comfort_block(values: dict) -> dict | None:
    """The ``comfort`` settings block, or None when the sheet is empty."""
    if not values:
        return None
    definitions = {column.key: column for column in COMFORT}
    missing = [key for key, column in definitions.items() if column.required and key not in values]
    if missing:
        raise WorkbookError(f"Comfort: missing parameters {missing}")
    parsed = {}
    for key, column in definitions.items():
        raw = values.get(key, "")
        if raw == "":
            if column.required:
                raise WorkbookError(f"Comfort: {key} is required")
            parsed[key] = None
            continue
        if column.kind == "choice":
            if raw.lower() not in column.choices:
                raise WorkbookError(f"Comfort: {key} must be one of {list(column.choices)}")
            parsed[key] = raw.lower() == "true"
            continue
        try:
            number = float(raw)
        except ValueError as error:
            raise WorkbookError(f"Comfort: {key} must be a number") from error
        if not math.isfinite(number):
            raise WorkbookError(f"Comfort: {key} must be finite")
        parsed[key] = number
    weekend = (parsed["occupied_weekend_start_h"], parsed["occupied_weekend_end_h"])
    if (weekend[0] is None) != (weekend[1] is None):
        raise WorkbookError("Comfort: give both weekend hours or neither")
    if parsed["pmv_low"] >= parsed["pmv_high"]:
        raise WorkbookError("Comfort: pmv_low must be below pmv_high")
    season = (parsed["heating_season_start_day"], parsed["heating_season_end_day"])
    if any(not float(day).is_integer() or not 1 <= day <= 365 for day in season):
        raise WorkbookError("Comfort: heating season days must be whole days in 1-365")
    band = (parsed["contract_band_low_C"], parsed["contract_band_high_C"])
    if (band[0] is None) != (band[1] is None) or (band[0] is not None and band[0] >= band[1]):
        raise WorkbookError("Comfort: give both contract band limits, low below high, or neither")
    return {"enabled": parsed["enabled"], "met": parsed["met"],
            "clo": {"heating_season": parsed["clo_heating_season"], "cooling_season": parsed["clo_cooling_season"]},
            "air_speed_m_s": parsed["air_speed_m_s"],
            "occupied": {"weekday": [parsed["occupied_weekday_start_h"], parsed["occupied_weekday_end_h"]],
                         "weekend": None if weekend[0] is None else list(weekend)},
            "pmv_band": [parsed["pmv_low"], parsed["pmv_high"]],
            "overheating_threshold_C": parsed["overheating_threshold_C"],
            "heating_season": [int(season[0]), int(season[1])],
            "contract_band_C": None if band[0] is None else list(band)}


def _check_unique(name: str, records: list[dict], keys: tuple[str, ...]) -> None:
    seen = set()
    for record in records:
        key = tuple(record[k] for k in keys)
        if key in seen:
            raise WorkbookError(f"{name}: duplicate {keys} {key}")
        seen.add(key)


UNIQUE = {"Reference_areas": ("building_id",), "Scenarios": ("scenario_id",), "Sensors": ("series_id",),
          "Meters": ("meter_id",)}


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_tables(content: dict, output: Path) -> list[str]:
    """Write one CSV per non-empty table and check it with the dt-kpi readers; return the empty tables."""
    from .streams import read_recorded, read_reference_areas, read_targets

    checks = {"recorded_kpis.csv": read_recorded, "targets.csv": read_targets,
              "reference_areas.csv": read_reference_areas}
    empty = []
    for name, (filename, columns) in TABLES.items():
        records = content["tables"][name]
        if not records:
            empty.append(name)
            continue
        path = output / filename
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=[c.key for c in columns], lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
        if filename in checks:
            checks[filename](path)
    return empty


def compile_workbook(workbook: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    """Write the CSV tables, ``comfort.json`` and ``manifest.json`` into a new directory."""
    workbook, output = Path(workbook).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    before = _sha256(workbook)
    content = read_workbook(workbook)
    for name, keys in UNIQUE.items():
        _check_unique(name, content["tables"][name], keys)
    comfort = _comfort_block(content["comfort"])
    output.mkdir(parents=True)
    try:
        empty = _write_tables(content, output)
        if comfort is not None:
            (output / "comfort.json").write_text(json.dumps(comfort, indent=2) + "\n", encoding="utf-8")
        if _sha256(workbook) != before:
            raise WorkbookError("the workbook changed while it was read")
    except Exception:
        # The folder did not exist before this call; leave nothing half-written.
        shutil.rmtree(output)
        raise
    manifest = dict(schema_version=SCHEMA_VERSION, status="complete", tool="dt-kpi-inputs", command=command,
                    workbook=str(workbook), workbook_sha256=before, empty_tables=empty,
                    rows={TABLES[name][0]: len(content["tables"][name]) for name in TABLES},
                    outputs={path.name: _sha256(path) for path in sorted(output.iterdir()) if path.is_file()})
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


def main(argv: list[str] | None = None) -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Compile the KPI input workbook into the CSV contracts")
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-kpi-inputs", *argv]
    print(f"KPI inputs written: {compile_workbook(args.workbook, args.output, command)}")
