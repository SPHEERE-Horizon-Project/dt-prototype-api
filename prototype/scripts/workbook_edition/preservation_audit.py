"""Audit a new workbook edition against its source edition.

Every formula must be textually identical; constants may differ only in the
planned cells (write blocks); styles, merged ranges, data validation,
conditional formats, defined names, sheet order/visibility and chart/drawing/
table parts must be unchanged. Cached results of formulas are expected to
change and are verified separately by native recalculation.

    python scripts/workbook_edition/preservation_audit.py --old a.xlsx --new b.xlsx --blocks blocks.json
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter


def style_key(c):
    return (c.number_format, c.font.b, c.font.i, str(c.font.color.rgb if c.font.color else None), c.fill.fill_type,
            str(c.fill.fgColor.rgb if c.fill.fgColor else None), c.alignment.wrap_text, c.alignment.horizontal,
            c.protection.locked)


def parts(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    return {k: sum(bool(re.match(p, n)) for n in names) for k, p in dict(
        charts=r"xl/charts/chart\d+\.xml", drawings=r"xl/drawings/drawing\d+\.xml",
        worksheets=r"xl/worksheets/sheet\d+\.xml", tables=r"xl/tables/", vba=r"xl/vbaProject").items()}


def audit(old, new, blocks):
    planned = {(b["sheet"], f"{get_column_letter(b['col'] + i)}{b['row']}")
               for b in blocks for i in range(len(b["values"]))}
    a, b = openpyxl.load_workbook(old), openpyxl.load_workbook(new)
    issues, cells, formulas, changed = [], 0, 0, 0
    if a.sheetnames != b.sheetnames:
        issues.append("sheet order/names differ")
    for name in a.sheetnames:
        x, y = a[name], b[name]
        if x.sheet_state != y.sheet_state:
            issues.append(f"{name}: visibility")
        if sorted(map(str, x.merged_cells.ranges)) != sorted(map(str, y.merged_cells.ranges)):
            issues.append(f"{name}: merged ranges")
        dv = lambda ws: sorted((str(d.sqref), d.type, d.formula1, d.formula2) for d in ws.data_validations.dataValidation)
        if dv(x) != dv(y):
            issues.append(f"{name}: data validation")
        if sorted(str(r.sqref) for r in x.conditional_formatting) != sorted(str(r.sqref) for r in y.conditional_formatting):
            issues.append(f"{name}: conditional formatting")
        for r in range(1, max(x.max_row, y.max_row) + 1):
            for c in range(1, max(x.max_column, y.max_column) + 1):
                cx, cy = x.cell(r, c), y.cell(r, c)
                cells += 1
                fx = isinstance(cx.value, str) and cx.value.startswith("=")
                if fx:
                    formulas += 1
                    if cx.value != cy.value:
                        issues.append(f"{name}!{cx.coordinate}: formula changed")
                elif (name, cx.coordinate) in planned:
                    changed += cx.value != cy.value
                elif cx.value != cy.value:
                    issues.append(f"{name}!{cx.coordinate}: unplanned constant change {cx.value!r} -> {cy.value!r}")
                if cx.value is not None and style_key(cx) != style_key(cy):
                    issues.append(f"{name}!{cx.coordinate}: style")
    names = lambda wb: sorted((n, str(v.attr_text)) for n, v in wb.defined_names.items())
    if names(a) != names(b):
        issues.append("defined names differ")
    if parts(old) != parts(new):
        issues.append(f"package parts {parts(old)} -> {parts(new)}")
    return dict(cells_compared=cells, formulas_identical=formulas - sum("formula changed" in i for i in issues),
                formulas=formulas, planned_cells=len(planned), planned_cells_changed=changed,
                unexpected_count=len(issues), unexpected=issues[:50], package_parts=parts(new))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--blocks", required=True)
    parser.add_argument("--out")
    args = parser.parse_args()
    result = audit(args.old, args.new, json.loads(Path(args.blocks).read_text(encoding="utf-8")))
    print(json.dumps({k: v for k, v in result.items() if k != "unexpected"}), result["unexpected"][:5])
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
