"""Collect BESTEST run folders into a compact evidence bundle with Markdown tables.

Reads the ``results.csv`` and ``manifest.json`` written by ``run_cases.py``; performs
no calculation other than counting classifications and differencing cases.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for entry in (str(ROOT / "src"), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from scripts.bestest.build_cases import load_cases  # noqa: E402

LOAD_OUTPUTS = ["annual_heating", "annual_cooling", "peak_heating", "peak_cooling"]
TEMPERATURE_OUTPUTS = ["max_temperature", "min_temperature", "mean_temperature"]
# Sensitivity pairs used by the Standard for diagnosis (Annex B8 nomenclature).
DIFFERENCES = [("620", "600"), ("640", "600"), ("650", "600"), ("900", "600"), ("920", "900"),
               ("940", "900"), ("950", "900")]
MARK = {"within": "", "borderline": " (b)", "outside": " (O)", "single_reference": ""}


def read(folder: Path) -> pd.DataFrame:
    return pd.read_csv(folder / "results.csv", dtype={"case_id": str}, keep_default_na=False,
                       na_values=[""]).astype({"occurrence": "string"})


def _cell(row) -> str:
    if row.status == "single_reference":
        return f"{row.value:.3f} ({row.difference_pct:+.0f} %)"
    return f"{row.value:.3f}{MARK[row.status]}"


def results_table(results: pd.DataFrame, outputs: list[str]) -> str:
    columns = [(s, m) for s in ("S0", "S1") for m in ("5R1C", "7R2C")]
    lines = ["| Case | Output | Reference | " + " | ".join(f"{s} {m}" for s, m in columns) + " |",
             "|---|---|---|" + "---|" * len(columns)]
    for case_id in load_cases():
        for output in outputs:
            part = results[(results.case_id == case_id) & (results.output == output)]
            if part.empty:
                continue
            first = part.iloc[0]
            reference = (f"{first.minimum:g}" if first.minimum == first.maximum
                         else f"{first.minimum:g} to {first.maximum:g}")
            cells = []
            for input_set, model in columns:
                row = part[(part.input_set == input_set) & (part.model == model)]
                cells.append(_cell(row.iloc[0]) if len(row) else "")
            lines.append(f"| {case_id} | {output.replace('_', ' ')} [{first.unit}] | {reference} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def counts_table(results: pd.DataFrame) -> str:
    table = (results.groupby(["input_set", "model", "status"]).size().unstack(fill_value=0)
             .reindex(columns=["within", "borderline", "outside", "single_reference"], fill_value=0))
    lines = ["| Input set | Network | Within | Borderline | Outside | Single reference (Case 195) |", "|---|---|---|---|---|---|"]
    for (input_set, model), row in table.iterrows():
        lines.append(f"| {input_set} | {model} | {row.within} | {row.borderline} | {row.outside} | {row.single_reference} |")
    return "\n".join(lines)


def differences_table(results: pd.DataFrame) -> str:
    value = results.set_index(["case_id", "output", "input_set", "model"]).value
    columns = [(s, m) for s in ("S0", "S1") for m in ("5R1C", "7R2C")]
    lines = ["| Difference | Output | " + " | ".join(f"{s} {m}" for s, m in columns) + " |", "|---|---|" + "---|" * len(columns)]
    for a, b in DIFFERENCES:
        for output in LOAD_OUTPUTS:
            cells = [f"{value[(a, output, s, m)] - value[(b, output, s, m)]:+.3f}" for s, m in columns]
            lines.append(f"| {a} - {b} | {output.replace('_', ' ')} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def sensitivity_table(base: pd.DataFrame, variant: pd.DataFrame) -> str:
    keys = ["case_id", "input_set", "model", "output"]
    joined = variant.set_index(keys)[["value", "unit"]].join(base.set_index(keys).value.rename("base"))
    lines = ["| Case | Set | Network | Output | Base | Variant | Difference |", "|---|---|---|---|---|---|---|"]
    for (case_id, input_set, model, output), row in joined.iterrows():
        difference = row.value - row.base
        text = f"{difference:+.2f} K" if row.unit == "degC" else (
            f"{100 * difference / row.base:+.1f} %" if abs(row.base) > 1e-9 else f"{difference:+.3f}")
        lines.append(f"| {case_id} | {input_set} | {model} | {output.replace('_', ' ')} | {row.base:.3f} | {row.value:.3f} | {text} |")
    return "\n".join(lines)


def collect(runs: Path, evidence: Path) -> Path:
    runs, evidence = Path(runs).resolve(), Path(evidence).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    hourly, quarter = read(runs / "base_1"), read(runs / "base_4")
    for folder in sorted(p for p in runs.iterdir() if (p / "results.csv").is_file()):
        shutil.copyfile(folder / "results.csv", evidence / f"results_{folder.name}.csv")
        shutil.copyfile(folder / "manifest.json", evidence / f"manifest_{folder.name}.json")
    steps_dir = evidence / "equivalence_steps"
    steps_dir.mkdir(exist_ok=True)
    for case_id in load_cases():
        for input_set in ("S0", "S1"):
            source = runs / "base_1" / "cases" / f"{case_id}_{input_set}_5R1C_1" / "pass2" / "inputs" / "equivalence_steps.json"
            shutil.copyfile(source, steps_dir / f"{case_id}_{input_set}.json")
    passes = hourly.assign(change=(hourly.value - hourly.value_first_pass).abs())
    sections = [
        "# BESTEST result tables (generated by scripts/bestest/report.py)", "",
        "Marks: (b) borderline, (O) outside the reference range. Case 195 shows the percentage difference "
        "from its single reference value. Loads in MWh and kW, temperatures in degrees Celsius.", "",
        "## Classification counts, 1 step per hour", "", counts_table(hourly), "",
        "## Classification counts, 4 steps per hour", "", counts_table(quarter), "",
        "## Loads, 1 step per hour", "", results_table(hourly, LOAD_OUTPUTS), "",
        "## Free-float temperatures, 1 step per hour", "", results_table(hourly, TEMPERATURE_OUTPUTS), "",
        "## Loads, 4 steps per hour", "", results_table(quarter, LOAD_OUTPUTS), "",
        "## Free-float temperatures, 4 steps per hour", "", results_table(quarter, TEMPERATURE_OUTPUTS), "",
        "## Differences between cases, 1 step per hour [MWh, kW]", "", differences_table(hourly), "",
        "## Initialisation: largest change between first and second pass, 1 step per hour", "",
        "| Unit | Largest absolute change | Case | Output |", "|---|---|---|---|"]
    for unit, group in passes.groupby("unit"):
        worst = group.loc[group.change.idxmax()]
        sections.append(f"| {unit} | {worst.change:.4f} | {worst.case_id} {worst.input_set} {worst.model} | {worst.output} |")
    for folder in sorted(p for p in runs.iterdir() if p.name.startswith("sens_") and (p / "results.csv").is_file()):
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        sections += ["", f"## Sensitivity: {manifest['variant']} (1 step per hour)", "", sensitivity_table(hourly, read(folder))]
    target = evidence / "result_tables.md"
    target.write_text("\n".join(sections) + "\n", encoding="utf-8")
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=Path, required=True, help="Folder holding base_1, base_4 and sens_* runs")
    parser.add_argument("--evidence", type=Path, required=True, help="Evidence folder to write into")
    args = parser.parse_args(argv)
    print(collect(args.runs, args.evidence))


if __name__ == "__main__":
    main()
