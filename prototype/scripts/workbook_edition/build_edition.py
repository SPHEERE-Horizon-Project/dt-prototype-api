"""Build a new verified edition of the monthly workbooks from regenerated values.

Steps per workbook: copy the source edition byte-for-byte to the target folder,
compute the changed constant cells against generated values
(:mod:`workbook_compare`), add the provenance/metadata cells, write them through
native Excel (``write_workbook_values.ps1``), then re-compare: the written file
must reproduce every generated value.

    python scripts/workbook_edition/build_edition.py --values values.json \
        --source-dir spreadsheets --target-dir spreadsheets/v0.6.0/unshaded \
        --metadata metadata.json --work <scratch dir>

``metadata.json``: {"MS"|"SI"|"VB": [{"sheet", "cell", "value"}]} literal text cells
(each must currently be a constant). Windows with Microsoft Excel is required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string

from workbook_compare import compare

FAMILIES = {"MS": "DT_Prototype_Monthly_SS_Energy.xlsx",
            "SI": "DT_Prototype_Monthly_SS_simplified_Energy.xlsx",
            "VB": "DT_Prototype_Monthly_SS_VBDD_Energy.xlsx"}
WRITER = Path(__file__).with_name("write_workbook_values.ps1")


def blocks(entries):
    """Group cell entries into contiguous single-row blocks."""
    cells = []
    for e in entries:
        col, row = re.match(r"([A-Z]+)(\d+)", e["cell"]).groups()
        cells.append((e["sheet"], int(row), column_index_from_string(col), e["value"]))
    cells.sort(key=lambda c: (c[0], c[1], c[2]))
    out = []
    for sheet, row, col, value in cells:
        last = out[-1] if out else None
        if last and last["sheet"] == sheet and last["row"] == row and last["col"] + len(last["values"]) == col:
            last["values"].append(value)
        else:
            out.append(dict(sheet=sheet, row=row, col=col, values=[value]))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--values", required=True)
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("--target-dir", required=True, type=Path)
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    args.target_dir.mkdir(parents=True, exist_ok=False)
    args.work.mkdir(parents=True, exist_ok=True)
    summary = {}
    for book, name in FAMILIES.items():
        source, target = args.source_dir / name, args.target_dir / name
        shutil.copy2(source, target)
        report, plan = compare(args.values, target, book)
        wb = openpyxl.load_workbook(target, data_only=False)
        for item in metadata.get(book, []):
            current = wb[item["sheet"]][item["cell"]].value
            if isinstance(current, str) and current.startswith("="):
                raise ValueError(f"metadata target {item['sheet']}!{item['cell']} is a formula")
        planned = plan + metadata.get(book, [])
        block_file = args.work / f"{target.parent.name}_{book}_blocks.json"
        block_file.write_text(json.dumps(blocks(planned)), encoding="utf-8")
        log = args.work / f"{target.parent.name}_{book}_write.json"
        subprocess.run(["pwsh", "-NoProfile", "-File", str(WRITER), "-Workbook", str(target.resolve()),
                        "-Blocks", str(block_file.resolve()), "-Log", str(log.resolve())], check=True)
        after, residual = compare(args.values, target, book)
        if residual:
            raise AssertionError(f"{name}: {len(residual)} generated values not reproduced after writing")
        summary[book] = dict(workbook=str(target).replace("\\", "/"), source=str(source).replace("\\", "/"),
                             source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                             sha256=hashlib.sha256(target.read_bytes()).hexdigest(), bytes=target.stat().st_size,
                             changed_value_cells=len(plan), metadata_cells=[f"{m['sheet']}!{m['cell']}" for m in metadata.get(book, [])],
                             changed_by_sheet={s: r["mismatches"] for s, r in report.items()},
                             compared_after_write=sum(r["compared"] for r in after.values()),
                             excel=json.loads(log.read_text(encoding="utf-8-sig")))
        print(name, "changed", len(plan), "metadata", len(metadata.get(book, [])), "re-compare OK")
    (args.work / f"{args.target_dir.name}_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
