"""``dt-kpi --settings <kpi_settings.json> --output <new directory>``."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .engine import run_kpis


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Catalogue-driven KPIs from completed exports (no simulation)")
    parser.add_argument("--settings", type=Path, required=True, help="KPI settings JSON (schema 1.0)")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-kpi", *argv]
    print(f"KPIs written: {run_kpis(args.settings, args.output, command)}")


if __name__ == "__main__":
    main()
