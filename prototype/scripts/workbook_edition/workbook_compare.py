"""Compare regenerated values with a workbook and optionally emit a cell write plan.

    python scripts/workbook_edition/workbook_compare.py --values values.json \
        --workbook spreadsheets/DT_Prototype_Monthly_SS_Energy.xlsx --book MS [--plan plan.json]

Rows and columns are located by header text and identity keys, never by
position. Only constant cells are compared or planned; a generated value that
targets a formula cell is an error. Tolerance: |delta| <= 1e-9 * max(1, |value|).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import openpyxl

KEYS = {
    "QSS_Inputs": ["case_id", "period_id"], "In_Cases": None, "In_Monthly": None, "Weather": ["period_id"],
    "Python_Reference": ["Variant", "Case ID", "Period"], "Tested_Results": ["case_id", "period_id"],
    "Energy_Reference": ["Scenario", "Building", "Representation", "Period"],
    "Energy_Inputs": ["Building", "Representation", "Period"],
}
BOOK_KEYS = {("VB", "In_Cases"): ["Case ID"], ("VB", "In_Monthly"): ["Case ID", "Period"],
             ("SI", "In_Cases"): ["case_id"], ("SI", "In_Monthly"): ["case_id", "period_id"]}


def norm(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def close(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return norm(a) == norm(b)
    if a is None or b is None:
        return a is b
    return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(b)))


def locate(ws, keys):
    for r in range(1, 15):
        headers = {str(c.value).strip(): c.column for c in ws[r] if c.value is not None}
        if all(k in headers for k in keys):
            return r, headers
    raise ValueError(f"{ws.title}: header with {keys} not found")


def compare(values_path, workbook_path, book):
    values = json.loads(Path(values_path).read_text(encoding="utf-8"))
    wb = openpyxl.load_workbook(workbook_path, data_only=False)
    report, plan = {}, []
    for name, entries in values.items():
        b, sheet = name.split(":")
        if b != book:
            continue
        keys = BOOK_KEYS.get((b, sheet)) or KEYS[sheet]
        ws = wb[sheet]
        header_row, headers = locate(ws, keys)
        rows = {}
        for r in range(header_row + 1, ws.max_row + 1):
            key = tuple(norm(ws.cell(r, headers[k]).value) for k in keys)
            if all(v != "None" for v in key):
                rows[key] = r
        stats = dict(rows_generated=len(entries), rows_in_workbook=len(rows), compared=0, mismatches=0,
                     missing_rows=0, missing_headers=[], max_abs=0.0, examples=[])
        covered = set()
        for entry in entries:
            key = tuple(norm(k) for k in entry["key"])
            r = rows.get(key)
            if r is None:
                stats["missing_rows"] += 1
                continue
            covered.add(key)
            for header, value in entry["values"].items():
                col = headers.get(header)
                if col is None:
                    if header not in stats["missing_headers"]:
                        stats["missing_headers"].append(header)
                    continue
                cell = ws.cell(r, col)
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    raise ValueError(f"{sheet}!{cell.coordinate} is a formula; refusing to compare/write {header}")
                stats["compared"] += 1
                if isinstance(value, (int, float)) and isinstance(cell.value, (int, float)):
                    stats["max_abs"] = max(stats["max_abs"], abs(float(value) - float(cell.value)))
                if not close(cell.value, value):
                    stats["mismatches"] += 1
                    if len(stats["examples"]) < 5:
                        stats["examples"].append([cell.coordinate, header, cell.value, value])
                    plan.append(dict(sheet=sheet, cell=cell.coordinate, value=value))
        stats["workbook_rows_not_generated"] = len(set(rows) - covered)
        report[sheet] = stats
    return report, plan


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--values", required=True)
    parser.add_argument("--workbook", required=True)
    parser.add_argument("--book", required=True, choices=["MS", "SI", "VB"])
    parser.add_argument("--plan")
    parser.add_argument("--report")
    args = parser.parse_args()
    report, plan = compare(args.values, args.workbook, args.book)
    for sheet, s in report.items():
        print(f"{sheet:18s} rows {s['rows_generated']:4d}/{s['rows_in_workbook']:4d} compared {s['compared']:6d} "
              f"mismatches {s['mismatches']:6d} missing_rows {s['missing_rows']} not_generated {s['workbook_rows_not_generated']} "
              f"max_abs {s['max_abs']:.3e} missing_headers {s['missing_headers']} {s['examples'][:2]}")
    if args.plan:
        Path(args.plan).write_text(json.dumps(plan), encoding="utf-8")
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
