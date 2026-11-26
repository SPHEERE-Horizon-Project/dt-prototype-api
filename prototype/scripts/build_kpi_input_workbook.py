"""Build the KPI input workbook template from the reader's column definitions.

    python scripts/build_kpi_input_workbook.py --output data/examples/KPI_inputs.xlsx [--examples]

Headers and the ``Fields`` sheet come from ``dt_prototype.postprocessing.workbook``,
so the template and the reader cannot drift apart. With ``--examples`` the
tables are filled from the hand-written example files of the repository; the
test suite compiles that workbook back and compares it with the same files.
Needs openpyxl (``pip install -e '.[kpi-inputs]'``).
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dt_prototype.postprocessing.workbook import COMFORT, COMFORT_HEADER, TABLES  # noqa: E402

EXAMPLES = {
    "Recorded_KPIs": ROOT / "configs" / "recorded_kpis_example.csv",
    "Targets": ROOT / "configs" / "targets_spheere.csv",
    "Reference_areas": ROOT / "data" / "examples" / "reference_areas_example.csv",
    "Scenarios": ROOT / "data" / "examples" / "scenarios_example.csv",
}
COMFORT_EXAMPLE = ROOT / "data" / "examples" / "comfort_example.json"
GUIDE = [
    "KPI input workbook for dt-kpi (schema 1.0).",
    "Each table sheet holds one CSV contract: the column names are in row 1, one record per row below.",
    "Enter literal values only. Formulas, error values, renamed headers and cells right of the table are rejected.",
    "Identifier columns are formatted as text so that leading zeros are kept; keep them as text.",
    "Units must equal the KPI catalogue unit of the row (configs/kpi_catalogue.csv).",
    "Compile with: dt-kpi-inputs --workbook <this file> --output <new folder>; then name the CSV files in the KPI settings.",
    "Recorded_KPIs -> recorded_kpis.csv (sources.recorded). Targets -> targets.csv (targets).",
    "Reference_areas -> reference_areas.csv (sources.reference_areas): an override that must agree with building_facts.csv.",
    "Scenarios, Sensors and Meters -> scenarios.csv, sensors.csv, meters.csv for the platform and later work packages.",
    "Comfort -> comfort.json, the comfort block of the KPI settings (used from WP5).",
    "The Fields sheet lists every column with its kind and meaning; it is generated and not read back.",
]


def _number(text: str):
    value = float(text)
    return int(value) if text.strip().lstrip("-").isdigit() else value


def _example_rows(name: str) -> list[list]:
    path = EXAMPLES.get(name)
    if path is None:
        return []
    _, columns = TABLES[name]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    kinds = {column.key: column.kind for column in columns}
    return [[_number(row[key]) if kinds[key] == "number" and row[key] != "" else (row[key] or None)
             for key in kinds] for row in rows]


def build(output: Path, examples: bool) -> Path:
    import openpyxl
    from openpyxl.styles import Font

    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    book = openpyxl.Workbook()
    guide = book.active
    guide.title = "Guide"
    for line in GUIDE:
        guide.append([line])
    bold = Font(bold=True)
    for name, (filename, columns) in TABLES.items():
        sheet = book.create_sheet(name)
        sheet.append([column.key for column in columns])
        for row_number, row in enumerate(_example_rows(name) if examples else [], start=2):
            for index, value in enumerate(row, start=1):
                sheet.cell(row_number, index, value)
        for index, column in enumerate(columns, start=1):
            sheet.cell(1, index).font = bold
            letter = sheet.cell(1, index).column_letter
            sheet.column_dimensions[letter].width = max(14, len(column.key) + 2)
            if column.kind != "number":
                # Text format keeps identifiers such as 001 as typed.
                for row_number in range(2, 201):
                    sheet.cell(row_number, index).number_format = "@"
    comfort = book.create_sheet("Comfort")
    comfort.append(list(COMFORT_HEADER))
    for index in range(1, 4):
        comfort.cell(1, index).font = bold
    values = {}
    if examples:
        block = json.loads(COMFORT_EXAMPLE.read_text(encoding="utf-8"))
        weekend = block["occupied"]["weekend"] or [None, None]
        values = dict(enabled="true" if block["enabled"] else "false", met=block["met"],
                      clo_heating_season=block["clo"]["heating_season"],
                      clo_cooling_season=block["clo"]["cooling_season"], air_speed_m_s=block["air_speed_m_s"],
                      occupied_weekday_start_h=block["occupied"]["weekday"][0],
                      occupied_weekday_end_h=block["occupied"]["weekday"][1],
                      occupied_weekend_start_h=weekend[0], occupied_weekend_end_h=weekend[1],
                      pmv_low=block["pmv_band"][0], pmv_high=block["pmv_band"][1],
                      overheating_threshold_C=block["overheating_threshold_C"],
                      heating_season_start_day=block["heating_season"][0],
                      heating_season_end_day=block["heating_season"][1],
                      contract_band_low_C=(block["contract_band_C"] or [None, None])[0],
                      contract_band_high_C=(block["contract_band_C"] or [None, None])[1])
    for column in COMFORT:
        comfort.append([column.key, values.get(column.key), column.meaning])
    fields = book.create_sheet("Fields")
    fields.append(["sheet", "column", "kind", "required", "choices", "meaning"])
    for index in range(1, 7):
        fields.cell(1, index).font = bold
    for name, (_, columns) in TABLES.items():
        for column in columns:
            fields.append([name, column.key, column.kind, "yes" if column.required else "no",
                           "|".join(column.choices), column.meaning])
    for column in COMFORT:
        fields.append(["Comfort", column.key, column.kind, "yes" if column.required else "no",
                       "|".join(column.choices), column.meaning])
    output.parent.mkdir(parents=True, exist_ok=True)
    book.save(output)
    return output


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--examples", action="store_true", help="Fill the tables from the repository examples")
    args = parser.parse_args(argv)
    print(f"Workbook written: {build(args.output, args.examples)}")


if __name__ == "__main__":
    main()
