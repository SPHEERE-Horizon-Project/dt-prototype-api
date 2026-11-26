"""Write data/examples/Project_inputs.xlsx: the tabular example as a project workbook.

The workbook holds configs/example_tabular.json with its geometry tables and libraries and
configs/energy_example.json. Compiling it with dt-project-workbook gives the same inputs.

    PYTHONPATH=src python scripts/build_project_workbook.py [--output data/examples/Project_inputs.xlsx]
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dt_prototype.project_workbook import write_workbook  # noqa: E402


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "examples" / "Project_inputs.xlsx")
    args = parser.parse_args(argv)
    path = write_workbook(ROOT / "configs" / "example_tabular.json", ROOT / "configs" / "energy_example.json",
                          args.output)
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
