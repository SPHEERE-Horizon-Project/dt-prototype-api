"""Compare the repository KPI catalogue with the external Synoptic sheet.

Reports codes present in only one of the two, KPI names that differ, and
codes whose variants do not share one name and family. The external
workbook is read, never modified.

Usage::

    python scripts/check_kpi_catalogue.py --synoptic <KPI_Catalogue_Extracted_Synoptic_updated.xlsx>
        [--catalogue configs/kpi_catalogue.csv] [--sheet Synoptic_All_KPIs]

Exit code 0 when nothing differs. Needs openpyxl (``pip install -e '.[dev]'``).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def read_synoptic(path: Path, sheet: str = "Synoptic_All_KPIs") -> dict[str, dict]:
    """Code -> {name, family} from the sheet; the header row holds 'Code' and 'KPI'."""
    try:
        import openpyxl
    except ImportError as error:
        raise SystemExit("Reading the Synoptic workbook needs openpyxl; install dt-prototype[dev]") from error
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(book[sheet].iter_rows(values_only=True))
    finally:
        book.close()
    header_index = next((i for i, row in enumerate(rows) if "Code" in row and "KPI" in row), None)
    if header_index is None:
        raise ValueError(f"{path}: no header row with 'Code' and 'KPI' in sheet {sheet}")
    header = list(rows[header_index])
    code, name, family = header.index("Code"), header.index("KPI"), header.index("Indicator family")
    entries = {}
    for row in rows[header_index + 1:]:
        if row[code] is None or not str(row[code]).strip():
            break  # the table ends at the first blank code; notes follow below it
        key = str(row[code]).strip()
        if key in entries:
            raise ValueError(f"{path}: duplicate code {key}")
        entries[key] = dict(name=str(row[name]).strip(), family=str(row[family]).strip())
    return entries


def compare(catalogue: Path, synoptic: dict[str, dict]) -> dict:
    frame = pd.read_csv(catalogue, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    names = frame.groupby("kpi_id", sort=False).agg(names=("name", lambda s: sorted(set(s))),
                                                     families=("family", lambda s: sorted(set(s))))
    inconsistent = [code for code, row in names.iterrows() if len(row.names) != 1 or len(row.families) != 1]
    ours = {code: dict(name=row.names[0], family=row.families[0]) for code, row in names.iterrows()}
    only_catalogue = sorted(set(ours) - set(synoptic))
    only_synoptic = sorted(set(synoptic) - set(ours))
    name_differences = [dict(code=code, repository=ours[code]["name"], synoptic=synoptic[code]["name"])
                        for code in ours if code in synoptic and ours[code]["name"] != synoptic[code]["name"]]
    family_differences = [dict(code=code, repository=ours[code]["family"], synoptic=synoptic[code]["family"])
                          for code in ours if code in synoptic and ours[code]["family"] != synoptic[code]["family"]]
    differs = only_catalogue or only_synoptic or name_differences or family_differences or inconsistent
    return dict(status="different" if differs else "identical", catalogue=str(catalogue),
                codes_in_catalogue=len(ours), codes_in_synoptic=len(synoptic), rows_in_catalogue=len(frame),
                only_in_catalogue=only_catalogue, only_in_synoptic=only_synoptic,
                name_differences=name_differences, family_differences=family_differences,
                codes_with_inconsistent_variants=inconsistent)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Compare configs/kpi_catalogue.csv with the Synoptic sheet")
    parser.add_argument("--synoptic", type=Path, required=True)
    parser.add_argument("--catalogue", type=Path, default=ROOT / "configs" / "kpi_catalogue.csv")
    parser.add_argument("--sheet", default="Synoptic_All_KPIs")
    args = parser.parse_args(argv)
    report = compare(args.catalogue, read_synoptic(args.synoptic, args.sheet))
    print(json.dumps(report, indent=2))  # ASCII escapes: safe on any console code page
    return 0 if report["status"] == "identical" else 1


if __name__ == "__main__":
    sys.exit(main())
