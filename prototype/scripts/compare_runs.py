"""Compare two completed run folders table by table.

Every CSV table (``*.csv`` and ``*.csv.gz``) below the two folders is matched by
its relative path. The result lists tables present in only one folder and, for
each common table, whether the table text is byte-identical (after
decompression for ``.csv.gz``, whose header holds a write time), the maximum absolute
difference of every numeric column, and any schema, row-count, missing-value or
text difference.

Rows are compared in file order and nothing is sorted, renamed or aligned: a
work package that claims "no behaviour change" must reproduce the tables
exactly. For a reviewed historical comparison across renamed folders use
``scripts/verify_reproduction.py`` instead.

Identity columns (named ``id`` or ending in ``_id`` or ``_name``) are always
compared as text, so ``"001"`` and ``"1"`` differ. Any other column is treated
as numeric when every non-blank cell in both tables parses as a number, and as
text otherwise. Blank cells must coincide. JSON manifests are not compared
because they hold paths and timestamps.

Exit code 0 when the inventories agree and every table agrees within the
tolerance (default 0.0), 1 otherwise.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

TABLE_SUFFIXES = (".csv", ".csv.gz")


def relative_tables(root: Path) -> list[str]:
    """Relative POSIX paths of all CSV tables below ``root``, sorted."""
    found = {path.relative_to(root).as_posix() for suffix in TABLE_SUFFIXES
             for path in root.rglob(f"*{suffix}") if path.is_file()}
    return sorted(found)


def content_sha256(path: Path) -> str:
    """SHA-256 of the table text; ``.csv.gz`` is hashed after decompression
    because the gzip header stores a write time."""
    digest = hashlib.sha256()
    opener = gzip.open if path.name.endswith(".gz") else open
    with opener(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_table(path: Path) -> pd.DataFrame:
    """Read every cell as text; blanks stay empty strings."""
    opener = gzip.open if path.name.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8-sig", newline="") as stream:
        return pd.read_csv(stream, dtype=str, keep_default_na=False, na_filter=False)


def is_identity(column: str) -> bool:
    """Identity columns are compared as text (same naming rule as the exports)."""
    return column == "id" or column.endswith(("_id", "_name"))


def _as_numbers(values: pd.Series) -> np.ndarray | None:
    """Float array (blank -> NaN) if every non-blank cell is numeric, else None."""
    text = values.str.strip()
    blank = text.eq("")
    numbers = pd.to_numeric(text.where(~blank), errors="coerce")
    if numbers[~blank].isna().any():
        return None
    return numbers.to_numpy(dtype=float)


def compare_tables(reference: pd.DataFrame, candidate: pd.DataFrame) -> dict:
    """Pure comparison of two text-read tables.

    Returns ``max_abs_difference`` (``None`` when no numeric column could be
    compared), per-column maxima and a list of issues. The tables agree when
    ``issues`` is empty and the maximum difference is within the caller's
    tolerance.
    """
    issues: list[str] = []
    columns: dict[str, float | None] = {}
    if list(reference.columns) != list(candidate.columns):
        only_ref = [c for c in reference.columns if c not in candidate.columns]
        only_new = [c for c in candidate.columns if c not in reference.columns]
        issues.append(f"columns differ: only in reference {only_ref}, only in candidate {only_new}"
                      if only_ref or only_new else "column order differs")
    if len(reference) != len(candidate):
        issues.append(f"row count differs: {len(reference)} vs {len(candidate)}")
    if issues:
        return {"max_abs_difference": None, "columns": columns, "issues": issues}
    for column in reference.columns:
        left, right = reference[column], candidate[column]
        a, b = (None, None) if is_identity(column) else (_as_numbers(left), _as_numbers(right))
        if a is not None and b is not None:
            if not np.array_equal(np.isnan(a), np.isnan(b)):
                issues.append(f"{column}: blank cells differ")
                columns[column] = None
                continue
            if not (np.array_equal(np.isposinf(a), np.isposinf(b))
                    and np.array_equal(np.isneginf(a), np.isneginf(b))):
                issues.append(f"{column}: infinite values differ")
                columns[column] = None
                continue
            finite = np.isfinite(a) & np.isfinite(b)
            columns[column] = float(np.abs(a[finite] - b[finite]).max()) if finite.any() else 0.0
        else:
            mismatched = int((left.to_numpy() != right.to_numpy()).sum())
            if mismatched:
                first = int(np.flatnonzero(left.to_numpy() != right.to_numpy())[0])
                issues.append(f"{column}: {mismatched} text cell(s) differ, first at row {first}")
    numeric = [value for value in columns.values() if value is not None]
    return {"max_abs_difference": max(numeric) if numeric else None, "columns": columns, "issues": issues}


def compare_runs(reference: Path, candidate: Path, tolerance: float = 0.0) -> dict:
    """Compare two run folders; see the module docstring."""
    reference, candidate = Path(reference).resolve(), Path(candidate).resolve()
    for folder in (reference, candidate):
        if not folder.is_dir():
            raise FileNotFoundError(f"Run folder not found: {folder}")
    if not tolerance >= 0.0:
        raise ValueError("tolerance must be a non-negative number")
    ref_tables, new_tables = relative_tables(reference), relative_tables(candidate)
    common = sorted(set(ref_tables) & set(new_tables))
    files: dict[str, dict] = {}
    for name in common:
        ref_path, new_path = reference / name, candidate / name
        identical = content_sha256(ref_path) == content_sha256(new_path)
        if identical:
            outcome = {"byte_identical": True, "max_abs_difference": 0.0, "columns": {}, "issues": []}
        else:
            outcome = {"byte_identical": False,
                       **compare_tables(read_table(ref_path), read_table(new_path))}
        difference = outcome["max_abs_difference"]
        outcome["agrees"] = (not outcome["issues"]
                             and (difference is None or difference <= tolerance))
        files[name] = outcome
    only_reference = sorted(set(ref_tables) - set(new_tables))
    only_candidate = sorted(set(new_tables) - set(ref_tables))
    maxima = [item["max_abs_difference"] for item in files.values() if item["max_abs_difference"] is not None]
    agrees = not only_reference and not only_candidate and all(item["agrees"] for item in files.values())
    return {
        "status": "identical" if agrees else "different",
        "reference": str(reference),
        "candidate": str(candidate),
        "tolerance": tolerance,
        "tables_compared": len(common),
        "byte_identical_tables": sum(item["byte_identical"] for item in files.values()),
        "max_abs_difference": max(maxima) if maxima else 0.0,
        "only_in_reference": only_reference,
        "only_in_candidate": only_candidate,
        "differing_tables": sorted(name for name, item in files.items() if not item["agrees"]),
        "files": files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", type=Path, required=True, help="Completed run folder used as reference")
    parser.add_argument("--candidate", type=Path, required=True, help="Completed run folder to check")
    parser.add_argument("--output", type=Path, help="New JSON file for the full report")
    parser.add_argument("--tolerance", type=float, default=0.0,
                        help="Largest accepted absolute difference (default 0.0)")
    args = parser.parse_args(argv)
    if args.output is not None and args.output.exists():
        parser.error(f"Refusing to overwrite {args.output}")
    report = compare_runs(args.reference, args.candidate, args.tolerance)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    summary = {key: value for key, value in report.items() if key != "files"}
    print(json.dumps(summary, indent=2))
    return 0 if report["status"] == "identical" else 1


if __name__ == "__main__":
    sys.exit(main())
