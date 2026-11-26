# Project workbook

One Excel file holds a whole tabular project: settings, geometry tables, envelope, schedule
and system libraries, and the energy configuration. `dt-project-workbook` compiles it into
the ordinary input files, which every command reads unchanged. Added on 15 November 2026
(WP14). The shipped `data/examples/Project_inputs.xlsx` is the tabular example
(`configs/example_tabular.json` with `configs/energy_example.json`), rebuilt with
`scripts/build_project_workbook.py`.

```bash
dt-project-workbook --workbook data/examples/Project_inputs.xlsx --output outputs/my_project
dt-energy-carriers --config outputs/my_project/project.json --energy-config outputs/my_project/energy.json --engine all --output outputs/my_run
dt-project-workbook --from-project configs/example_tabular.json --energy-config configs/energy_example.json --write-workbook my_inputs.xlsx
```

(`runners/run_Project_workbook.py` without installation.) The workbook needs `openpyxl`
(`pip install dt-prototype[kpi-inputs]`). The output folder must be new; it holds
`project.json`, `geometry/buildings.csv`, `zones.csv`, `surfaces.csv`, `envelopes.json`,
`schedules.json`, `systems.json`, `energy.json` and `manifest.json` (workbook hash and the
hash of every file written). After writing, the files are read back with the project
reader (including geometry preprocessing) and the energy-configuration reader; a failure
leaves a manifest with `status: failed` and the error.

## Sheets

| Sheet | Columns | Becomes |
|---|---|---|
| `README` | text | ignored |
| `Project` | `path, type, value` | `project.json` (`schema_version`, `description`, `inputs`, `operating`, `dynamic`, `simplified`, `shading`), the header of `energy.json` (`energy.*` rows) and library comments (`library.*`) |
| `Buildings`, `Zones`, `Surfaces` | the columns of the tabular geometry CSV files ([data contracts](data_contracts.md)) | `geometry/*.csv` |
| `Envelopes` | `envelope_id, path, type, value` | `envelopes.json` |
| `Schedules` | `end_use, path, type, value` | `schedules.json` |
| `Systems` | `group, system_id, path, type, value` (`group` = `heating_systems` or `cooling_systems`) | `systems.json` |
| `Carriers` | `carrier` and the factor fields of the energy configuration, `source` | `energy.json` carriers |
| `Technologies` | `technology_id, path, type, value` | `energy.json` technologies |
| `Services` | `building_id, path, type, value` | `energy.json` buildings (services, PV, solar thermal, ...) |

`path` is a dotted field name inside the item, with list items by position: for example
`ext_wall.layers.0.thickness` in `Envelopes`, `people.weekday` in `Schedules`,
`dynamic.model` or `inputs.weather_epw` in `Project`. `type` is one of `number`,
`integer`, `text`, `boolean` (TRUE or FALSE), `null` or `json` (a JSON list or object
written in the cell, used for 24-hour profiles and short lists). A row with empty `type`
and `value` is a placeholder for an optional field and is left out: the shipped workbook
lists `dynamic.heating_max_power`, `dynamic.cooling_max_power` and
`dynamic.ideal_load_convective_fraction` (WP16) this way.

Rules: paths in the `Project` sheet (`inputs.weather_epw`, `shading.factors_file`) are
relative to the workbook; `inputs.geometry`, `geometry_format`, `envelopes`, `schedules`
and `systems` are written by the compiler and refused in the sheet. Identifiers are kept
as text. Formulas, unknown sheets, unknown or repeated paths, non-consecutive list
positions, values that do not match their type and malformed JSON are refused with the
sheet and row.

## Exactness

Compiling the shipped workbook gives files equal to the sources (geometry CSV files
byte-identical, JSON equal with the same key order and number types), and a run identical
to the WP0 baseline: Monthly_SS 40 of 40 and all engines 320 of 320 tables byte-identical
(`reports/wp14_project_workbook_20261115`, before the 5R1C capacity correction of WP17b;
the compiled inputs are unchanged by it, and `tests/test_project_workbook.py` compares the
compiled run with the tabular example under the current code). openpyxl writes decimal numbers with 16
significant digits, which drops the last digit of some doubles; while saving a workbook the
command writes every decimal with its shortest exact form instead. Excel itself keeps all
digits when it saves.

Only tabular projects can be written as a workbook: GeoJSON footprints have no table form;
convert them with `dt-prepare` (`geometry_format: tabular`) first, which drops the
coordinates that detailed shading needs.
