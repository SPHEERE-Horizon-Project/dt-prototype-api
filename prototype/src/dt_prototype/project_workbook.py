"""Project workbook: one Excel file compiled into the existing project inputs (WP14).

``dt-project-workbook --workbook <xlsx> --output <new dir>`` writes
``project.json``, ``geometry/`` (``buildings.csv``, ``zones.csv``,
``surfaces.csv``: the tabular geometry contract), ``envelopes.json``,
``schedules.json``, ``systems.json``, ``energy.json`` and ``manifest.json``, and
checks the result with the project and energy-configuration readers. The
outputs are ordinary inputs: run them with ``dt-energy-carriers`` or any other
command. ``--from-project <project.json> --energy-config <energy.json>
--write-workbook <xlsx>`` writes the workbook of an existing tabular project.

Sheets (the ``README`` sheet is ignored):

==============  ==========================================================  =====================
sheet           columns                                                     becomes
==============  ==========================================================  =====================
Project         path, type, value                                           project.json (all but
                                                                            the library paths),
                                                                            energy.json header,
                                                                            library comments
Buildings       the columns of geometry/buildings.csv                       geometry/buildings.csv
Zones           the columns of geometry/zones.csv                           geometry/zones.csv
Surfaces        the columns of geometry/surfaces.csv                        geometry/surfaces.csv
Envelopes       envelope_id, path, type, value                              envelopes.json
Schedules       end_use, path, type, value                                  schedules.json
Systems         group, system_id, path, type, value                         systems.json
Carriers        carrier and the factor fields of the energy configuration   energy.json carriers
Technologies    technology_id, path, type, value                            energy.json technologies
Services        building_id, path, type, value                              energy.json buildings
==============  ==========================================================  =====================

``path`` is a dotted field name inside the item, list items by position
(``ext_wall.layers.0.thickness``). ``type`` is ``number``, ``integer``,
``text``, ``boolean`` (TRUE/FALSE), ``null`` or ``json`` (a JSON list or object
written in the cell, used for profiles such as 24 hourly values). A row with
an empty type and value is a placeholder for an optional field and is left out
(the shipped workbook lists ``dynamic.ideal_load_convective_fraction`` this
way). Paths in the Project sheet (``inputs.weather_epw``) are relative to the
workbook. Identifiers are kept as text. Formulas are refused.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import sys

from dt_prototype import __version__

SCHEMA_VERSION = "1.0"
TYPES = ("number", "integer", "text", "boolean", "null", "json")
GEOMETRY = {"Buildings": "buildings.csv", "Zones": "zones.csv", "Surfaces": "surfaces.csv"}
LIBRARIES = {"Envelopes": ("envelopes", "envelopes.json", ("envelope_id",)),
             "Schedules": ("end_uses", "schedules.json", ("end_use",)),
             "Systems": (None, "systems.json", ("group", "system_id")),
             "Technologies": ("technologies", None, ("technology_id",)),
             "Services": ("buildings", None, ("building_id",))}
SHEETS = ("Project", "Buildings", "Zones", "Surfaces", "Envelopes", "Schedules", "Systems", "Carriers",
          "Technologies", "Services")
SYSTEM_GROUPS = ("heating_systems", "cooling_systems")
LIBRARY_KEYS = {"envelopes": "envelopes", "schedules": "schedules", "systems": "systems"}
# Optional project fields listed as placeholders in a written workbook.
PLACEHOLDERS = ("dynamic.heating_max_power", "dynamic.cooling_max_power", "dynamic.ideal_load_convective_fraction")
README = (
    "Project workbook of DT-Prototype (schema 1.0). Compile with: dt-project-workbook --workbook <this file> "
    "--output <new folder>.",
    "Sheets Buildings, Zones, Surfaces: one row per building, zone, surface, as the tabular geometry CSV files.",
    "Sheet Carriers: one row per energy carrier with its factors and source.",
    "Other sheets: one row per field. path = dotted field name (list items by position), type = number, integer, "
    "text, boolean, null or json, value = the value (json: a JSON list or object, e.g. 24 hourly values).",
    "Leave type and value empty to leave an optional field out. Paths in the Project sheet are relative to this "
    "file. Do not use formulas.",
)


class WorkbookError(ValueError):
    """The workbook does not follow the template or holds an invalid cell."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _openpyxl():
    try:
        import openpyxl
    except ImportError as error:
        raise WorkbookError("the project workbook needs openpyxl; install dt-prototype[kpi-inputs]") from error
    return openpyxl


# --------------------------------------------------------------------------------------------- #
# Flattening nested JSON into rows and back
# --------------------------------------------------------------------------------------------- #
def flatten(value, prefix: str = "") -> list[tuple[str, str, object]]:
    """(path, type, cell value) rows of a JSON object; lists of objects are expanded by position."""
    rows = []
    if isinstance(value, dict):
        if not value and prefix:
            return [(prefix, "json", "{}")]
        for key, item in value.items():
            if not isinstance(key, str) or not key or "." in key or key.isdigit():
                raise WorkbookError(f"key {key!r} under {prefix or 'the top level'} cannot be written as a path")
            rows += flatten(item, f"{prefix}.{key}" if prefix else key)
        return rows
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        for index, item in enumerate(value):
            rows += flatten(item, f"{prefix}.{index}")
        return rows
    return [(prefix, *_cell(value))]


def _cell(value) -> tuple[str, object]:
    if value is None:
        return "null", None
    if isinstance(value, bool):
        return "boolean", value
    if isinstance(value, int):
        return "integer", value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise WorkbookError("non-finite numbers cannot be written")
        return "number", value
    if isinstance(value, str):
        return "text", value
    return "json", json.dumps(value, allow_nan=False)


def typed(kind: str, value, label: str):
    """The JSON value of a (type, cell) pair; strict."""
    if kind not in TYPES:
        raise WorkbookError(f"{label}: type must be one of {list(TYPES)}")
    if kind == "null":
        if value not in (None, ""):
            raise WorkbookError(f"{label}: a null row has an empty value")
        return None
    if value is None or (isinstance(value, str) and value == "" and kind != "text"):
        raise WorkbookError(f"{label}: missing value")
    if kind == "text":
        return "" if value is None else str(value) if not isinstance(value, float) else repr(value)
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.upper() in ("TRUE", "FALSE"):
            return value.upper() == "TRUE"
        raise WorkbookError(f"{label}: boolean must be TRUE or FALSE")
    if kind in ("number", "integer"):
        if isinstance(value, bool):
            raise WorkbookError(f"{label}: {kind} expected, got a boolean")
        if isinstance(value, str):
            try:
                value = float(value) if kind == "number" else int(value)
            except ValueError:
                raise WorkbookError(f"{label}: {value!r} is not a {kind}") from None
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise WorkbookError(f"{label}: {kind} expected")
        if kind == "integer":
            if float(value) != int(value):
                raise WorkbookError(f"{label}: integer expected, got {value}")
            return int(value)
        return float(value)
    try:
        parsed = json.loads(str(value), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    except (ValueError, TypeError) as error:
        raise WorkbookError(f"{label}: not valid JSON ({error})") from None
    if not isinstance(parsed, (list, dict)):
        raise WorkbookError(f"{label}: json type holds a list or an object")
    return parsed


def _factor(value, label):
    """A carrier factor: the cell's number as stored (integer or decimal)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            raise WorkbookError(f"{label}: finite number expected")
        return value
    return typed("number", value, label)


def unflatten(rows: list[tuple[str, object]], label: str) -> dict:
    """Nested JSON object from (path, value) rows; lists from consecutive positions."""
    root: dict = {}
    for path, value in rows:
        parts = path.split(".")
        if not path or any(not part for part in parts):
            raise WorkbookError(f"{label}: malformed path {path!r}")
        target = root
        for depth, part in enumerate(parts):
            last = depth == len(parts) - 1
            nxt = None if last else parts[depth + 1]
            container = [] if nxt is not None and nxt.isdigit() else {}
            if isinstance(target, list):
                index = int(part)
                if index > len(target):
                    raise WorkbookError(f"{label}: {path}: list positions must be consecutive from 0")
                if index == len(target):
                    target.append(value if last else container)
                elif last:
                    raise WorkbookError(f"{label}: duplicate path {path}")
                target = target[index]
            else:
                if part.isdigit():
                    raise WorkbookError(f"{label}: {path}: a position needs a list")
                if last:
                    if part in target:
                        raise WorkbookError(f"{label}: duplicate path {path}")
                    target[part] = value
                else:
                    target = target.setdefault(part, container)
                    if not isinstance(target, (dict, list)):
                        raise WorkbookError(f"{label}: {path}: conflicts with a value")
    return root


# --------------------------------------------------------------------------------------------- #
# Reading the workbook
# --------------------------------------------------------------------------------------------- #
def _literal(cell, label):
    if getattr(cell, "data_type", None) in {"f", "e"} or (isinstance(cell.value, str) and cell.value.startswith("=")):
        raise WorkbookError(f"{label}: input must be a literal value, not a formula or error")
    value = cell.value
    return value.strip() if isinstance(value, str) else value


def _sheet_rows(book, name: str) -> tuple[list[str], list[tuple[int, list]]]:
    if name not in book.sheetnames:
        raise WorkbookError(f"sheet {name!r} is missing")
    sheet = book[name]
    rows = list(sheet.iter_rows())
    if not rows:
        raise WorkbookError(f"sheet {name!r} is empty")
    header = [_literal(cell, f"{name}!{cell.coordinate}") for cell in rows[0]]
    while header and header[-1] in (None, ""):
        header.pop()
    if not header or any(not isinstance(h, str) or not h for h in header) or len(set(header)) != len(header):
        raise WorkbookError(f"sheet {name!r}: the first row must hold unique column names")
    body = []
    for row in rows[1:]:
        values = [_literal(cell, f"{name}!{cell.coordinate}") for cell in row[:len(header)]]
        values += [None] * (len(header) - len(values))
        extra = [cell for cell in row[len(header):] if cell.value not in (None, "")]
        if extra:
            raise WorkbookError(f"{name}!{extra[0].coordinate}: value outside the named columns")
        if all(v in (None, "") for v in values):
            continue
        body.append((row[0].row, values))
    return header, body


def _path_rows(book, name: str, keys: tuple[str, ...]) -> dict:
    """{key tuple: [(path, value), ...]} in sheet order."""
    header, body = _sheet_rows(book, name)
    expected = [*keys, "path", "type", "value"]
    if header != expected:
        raise WorkbookError(f"sheet {name!r}: columns must be {expected}")
    grouped: dict = {}
    for row, values in body:
        label = f"{name} row {row}"
        record = dict(zip(header, values))
        ids = tuple("" if record[k] is None else str(record[k]) if not isinstance(record[k], float)
                    else repr(record[k]) for k in keys)
        path = record["path"]
        if not isinstance(path, str) or not path:
            raise WorkbookError(f"{label}: path is missing")
        if record["type"] in (None, "") and record["value"] in (None, ""):
            continue  # placeholder of an optional field
        if any(not part for part in ids) and not (name == "Project"):
            raise WorkbookError(f"{label}: {', '.join(keys)} must be given")
        grouped.setdefault(ids, []).append((path, typed(record["type"], record["value"], label)))
    return grouped


def _table(book, name: str) -> tuple[list[str], list[list[str]]]:
    header, body = _sheet_rows(book, name)
    rows = []
    for row, values in body:
        cells = []
        for column, value in zip(header, values):
            if value is None:
                cells.append("")
            elif isinstance(value, bool):
                raise WorkbookError(f"{name} row {row}, {column}: booleans are not used in this sheet")
            elif isinstance(value, float):
                cells.append(repr(value))
            else:
                cells.append(str(value))
        rows.append(cells)
    return header, rows


def read_workbook(path: str | Path) -> dict:
    """The JSON contents and geometry tables of a project workbook (no files written)."""
    path = Path(path).resolve()
    book = _openpyxl().load_workbook(path, data_only=False)
    unknown = set(book.sheetnames) - set(SHEETS) - {"README"}
    if unknown:
        raise WorkbookError(f"unknown sheets {sorted(unknown)}")
    project_rows = _path_rows(book, "Project", ())
    flat = project_rows.get((), [])
    sections = unflatten(flat, "Project")
    energy_header = sections.pop("energy", None)
    comments = sections.pop("library", {})
    if energy_header is None:
        raise WorkbookError("Project: the energy.* rows (schema_version, scenario_id, currency, ...) are missing")
    weather = sections.get("inputs", {}).get("weather_epw")
    if not isinstance(weather, str) or not weather:
        raise WorkbookError("Project: inputs.weather_epw is missing")
    sections["inputs"]["weather_epw"] = str((path.parent / weather).resolve())
    for key in ("geometry", "geometry_format", "envelopes", "schedules", "systems"):
        if key in sections.get("inputs", {}):
            raise WorkbookError(f"Project: inputs.{key} is written by the compiler; remove the row")
    if "factors_file" in sections.get("shading", {}):
        sections["shading"]["factors_file"] = str((path.parent / sections["shading"]["factors_file"]).resolve())
    geometry = {name: _table(book, name) for name in GEOMETRY}
    libraries = {}
    for sheet, (wrapper, _, keys) in LIBRARIES.items():
        grouped = _path_rows(book, sheet, keys)
        if sheet == "Systems":
            content = {group: {} for group in SYSTEM_GROUPS}
            for (group, system), rows in grouped.items():
                if group not in SYSTEM_GROUPS:
                    raise WorkbookError(f"Systems: group must be one of {list(SYSTEM_GROUPS)}")
                content[group][system] = unflatten(rows, f"Systems {group}/{system}")
        else:
            content = {ids[0]: unflatten(rows, f"{sheet} {ids[0]}") for ids, rows in grouped.items()}
        libraries[sheet] = content
    header, carrier_rows = _sheet_rows(book, "Carriers")
    from dt_prototype.Energy_carriers.config import FACTOR_FIELDS
    expected = ["carrier", *FACTOR_FIELDS, "source"]
    if header != expected:
        raise WorkbookError(f"sheet 'Carriers': columns must be {expected}")
    carriers = {}
    for row, values in carrier_rows:
        record = dict(zip(header, values))
        name = record.pop("carrier")
        if not isinstance(name, str) or not name or name in carriers:
            raise WorkbookError(f"Carriers row {row}: carrier must be unique text")
        carriers[name] = {key: _factor(record[key], f"Carriers row {row}, {key}") for key in FACTOR_FIELDS}
        carriers[name]["source"] = typed("text", record["source"] or "", f"Carriers row {row}, source")
    envelopes = {**({"_comment": comments["envelopes"]} if "envelopes" in comments else {}),
                 "envelopes": libraries["Envelopes"]}
    schedules = {**({"_comment": comments["schedules"]} if "schedules" in comments else {}),
                 "end_uses": libraries["Schedules"]}
    systems = {**({"_comment": comments["systems"]} if "systems" in comments else {}), **libraries["Systems"]}
    energy = {**energy_header, "carriers": carriers, "technologies": libraries["Technologies"],
              "buildings": libraries["Services"]}
    return dict(project=sections, geometry=geometry, envelopes=envelopes, schedules=schedules, systems=systems,
                energy=energy)


# --------------------------------------------------------------------------------------------- #
# Compiling
# --------------------------------------------------------------------------------------------- #
def _write_json(path: Path, data) -> None:
    path.write_bytes((json.dumps(data, indent=2, allow_nan=False) + "\n").encode("utf-8"))


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.write_bytes(buffer.getvalue().encode("utf-8"))


def compile_workbook(workbook: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    workbook, output = Path(workbook).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    before = _sha256(workbook)
    content = read_workbook(workbook)
    output.mkdir(parents=True)
    try:
        return _compile(content, workbook, before, output, command)
    except Exception as error:
        _write_json(output / "manifest.json", dict(schema_version=SCHEMA_VERSION, status="failed",
                                                   tool="dt-project-workbook", version=__version__,
                                                   workbook=str(workbook), workbook_sha256=before,
                                                   error=f"{type(error).__name__}: {error}"))
        raise


def _compile(content: dict, workbook: Path, before: str, output: Path, command) -> Path:
    from dt_prototype.common.project import ProjectInputs
    from dt_prototype.Energy_carriers.config import EnergyConfig
    (output / "geometry").mkdir()
    for sheet, filename in GEOMETRY.items():
        _write_csv(output / "geometry" / filename, *content["geometry"][sheet])
    for name in ("envelopes", "schedules", "systems"):
        _write_json(output / f"{name}.json", content[name])
    project = content["project"]
    inputs = project.setdefault("inputs", {})
    ordered = dict(geometry="geometry", geometry_format="tabular", weather_epw=inputs.pop("weather_epw"),
                   envelopes="envelopes.json", schedules="schedules.json", systems="systems.json")
    project["inputs"] = {**ordered, **inputs}
    _write_json(output / "project.json", project)
    _write_json(output / "energy.json", content["energy"])
    # The compiled files must be readable by the project and energy readers.
    ProjectInputs.load(output / "project.json").preprocess()
    EnergyConfig.from_dict(json.loads((output / "energy.json").read_text(encoding="utf-8")))
    if _sha256(workbook) != before:
        raise WorkbookError("the workbook changed while it was compiled")
    files = sorted(p for p in output.rglob("*") if p.is_file())
    manifest = dict(schema_version=SCHEMA_VERSION, status="complete", tool="dt-project-workbook",
                    version=__version__, timestamp_utc=datetime.now(timezone.utc).isoformat(), command=command,
                    workbook=str(workbook), workbook_sha256=before, weather_epw=project["inputs"]["weather_epw"],
                    output_hashes={p.relative_to(output).as_posix(): _sha256(p) for p in files})
    _write_json(output / "manifest.json", manifest)
    return output


# --------------------------------------------------------------------------------------------- #
# Writing a workbook from an existing tabular project
# --------------------------------------------------------------------------------------------- #
def _number_or_text(text: str):
    try:
        number = float(text)
    except ValueError:
        return text
    if not math.isfinite(number):
        return text
    return int(number) if text.lstrip("-").isdigit() else number


ID_COLUMNS = {"building_id", "building_name", "zone_id", "zone_name", "envelope", "heating_system", "cooling_system",
              "solar_technologies", "end_use", "surface_type", "boundary_condition"}


def write_workbook(project_json: str | Path, energy_json: str | Path, workbook: str | Path) -> Path:
    from dt_prototype.common.json_io import load_json
    from dt_prototype.Energy_carriers.config import FACTOR_FIELDS
    project_json, energy_json, workbook = Path(project_json).resolve(), Path(energy_json).resolve(), Path(workbook)
    if workbook.exists():
        raise FileExistsError(f"Refusing to overwrite {workbook}")
    project = load_json(project_json)
    energy = load_json(energy_json)
    inputs = dict(project["inputs"])
    if inputs.get("geometry_format") != "tabular":
        raise WorkbookError("only tabular projects can be written as a workbook; convert GeoJSON with dt-prepare first")
    base = project_json.parent
    libraries = {key: load_json(base / inputs[key]) for key in ("envelopes", "schedules", "systems")}
    geometry_dir = base / inputs["geometry"]
    openpyxl = _openpyxl()
    book = openpyxl.Workbook()
    readme = book.active
    readme.title = "README"
    for line in README:
        readme.append([line])
    sheet = book.create_sheet("Project")
    sheet.append(["path", "type", "value"])
    workbook_dir = workbook.resolve().parent
    import os
    for key in ("geometry", "geometry_format", "envelopes", "schedules", "systems"):
        inputs.pop(key)
    inputs["weather_epw"] = os.path.relpath((base / inputs["weather_epw"]).resolve(), workbook_dir)
    data = {k: v for k, v in project.items() if k != "inputs"}
    data = {"schema_version": data.pop("schema_version"), **({"description": data.pop("description")}
                                                             if "description" in data else {}),
            "inputs": inputs, **data}
    if "factors_file" in data.get("shading", {}):
        data["shading"]["factors_file"] = os.path.relpath((base / data["shading"]["factors_file"]).resolve(),
                                                          workbook_dir)
    rows = flatten(data)
    present = {row[0] for row in rows}
    for placeholder in PLACEHOLDERS:
        if placeholder not in present:
            rows.append((placeholder, None, None))
    rows += flatten({k: v for k, v in energy.items() if k not in ("carriers", "technologies", "buildings")},
                    "energy")
    for name, content in libraries.items():
        if "_comment" in content:
            rows += flatten(content["_comment"], f"library.{name}")
    for row in rows:
        sheet.append(list(row))
    for name, filename in GEOMETRY.items():
        sheet = book.create_sheet(name)
        with (geometry_dir / filename).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            header = next(reader)
            sheet.append(header)
            for record in reader:
                sheet.append([value if column in ID_COLUMNS else _number_or_text(value)
                              for column, value in zip(header, record)])
    sources = {"Envelopes": libraries["envelopes"]["envelopes"], "Schedules": libraries["schedules"]["end_uses"],
               "Technologies": energy["technologies"], "Services": energy["buildings"]}
    for name, items in sources.items():
        keys = LIBRARIES[name][2]
        sheet = book.create_sheet(name)
        sheet.append([*keys, "path", "type", "value"])
        for item_id, item in items.items():
            for path, kind, value in flatten(item):
                sheet.append([item_id, path, kind, value])
    sheet = book.create_sheet("Systems")
    sheet.append(["group", "system_id", "path", "type", "value"])
    for group in SYSTEM_GROUPS:
        for system_id, item in libraries["systems"].get(group, {}).items():
            for path, kind, value in flatten(item):
                sheet.append([group, system_id, path, kind, value])
    extra = set(libraries["systems"]) - set(SYSTEM_GROUPS) - {"_comment"}
    if extra:
        raise WorkbookError(f"systems library: unsupported top-level keys {sorted(extra)}")
    sheet = book.create_sheet("Carriers")
    sheet.append(["carrier", *FACTOR_FIELDS, "source"])
    for carrier, factors in energy["carriers"].items():
        sheet.append([carrier, *[factors[k] for k in FACTOR_FIELDS], factors["source"]])
    order = ["README", *SHEETS]
    book._sheets = [book[name] for name in order]
    workbook.parent.mkdir(parents=True, exist_ok=True)
    with exact_floats():
        book.save(workbook)
    return workbook


@contextmanager
def exact_floats():
    """Write floats with repr while saving: openpyxl's "%.16g" drops the 17th digit some doubles need.

    The patch applies only inside this block and is undone afterwards.
    """
    from openpyxl.cell import _writer
    original = _writer.safe_string

    def exact(value):
        if isinstance(value, float) and math.isfinite(value):
            return repr(value)
        return original(value)

    _writer.safe_string = exact
    try:
        yield
    finally:
        _writer.safe_string = original


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile a project workbook into the project inputs, or write one")
    parser.add_argument("--workbook", type=Path, help="Project workbook (.xlsx) to compile")
    parser.add_argument("--output", type=Path, help="New output directory for the compiled inputs")
    parser.add_argument("--from-project", type=Path, help="Tabular project.json to write as a workbook")
    parser.add_argument("--energy-config", type=Path, help="Energy configuration of --from-project")
    parser.add_argument("--write-workbook", type=Path, help="New workbook file written from --from-project")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-project-workbook", *argv]
    if args.from_project:
        if not args.energy_config or not args.write_workbook or args.workbook or args.output:
            parser.error("--from-project needs --energy-config and --write-workbook only")
        print(f"Workbook written: {write_workbook(args.from_project, args.energy_config, args.write_workbook)}")
        return 0
    if not args.workbook or not args.output:
        parser.error("--workbook and --output are required to compile")
    print(f"Project inputs written: {compile_workbook(args.workbook, args.output, command)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
