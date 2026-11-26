"""Summary tables of a capacity_5r1c.py run, for the WP17a report.

    python scripts/investigations/summarise_capacity_5r1c.py --run <capacity_5r1c output> --report <report folder>
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil

import pandas as pd

ORDER = ["C0", "C0n", "C0f", "C0nf", "C1", "C1s", "C2_very_light", "C2_light", "C2_medium", "C2_heavy",
         "C2_very_heavy", "x0.5", "x1.5", "x2", "x3"]


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    run, report = args.run, args.report
    report.mkdir(parents=True, exist_ok=True)
    for name in ("capacities.csv", "construction_kappas.csv", "settings.json"):
        shutil.copyfile(run / name, report / name)
    results = pd.read_csv(run / "bestest_results.csv", dtype={"case_id": str})
    results.to_csv(report / "bestest_results.csv", index=False)
    results["mass"] = results.case_id.str[0].map({"6": "low", "1": "low", "9": "high"})
    graded = results[results.status != "single_reference"]
    summary = (graded.groupby(["steps_per_hour", "variant", "mass", "status"]).size()
               .unstack("status", fill_value=0).reset_index())
    summary["order"] = summary.variant.map({v: i for i, v in enumerate(ORDER)})
    summary.sort_values(["steps_per_hour", "order", "mass"]).drop(columns="order").to_csv(
        report / "bestest_summary.csv", index=False)
    wide = results.pivot_table(index=["steps_per_hour", "case_id", "output"], columns="variant", values="status",
                               aggfunc="first")
    changed = wide[(wide.ne(wide["C0"], axis=0)).any(axis=1) | wide["C0"].ne("within")]
    changed.to_csv(report / "bestest_status_by_variant.csv")
    annual = pd.read_csv(run / "example_annual.csv", dtype={"building_id": str}, keep_default_na=False)
    annual["network"] = (annual.engine + " " + annual.model).str.strip()
    totals = annual.groupby(["network", "variant"])[["zone_heating_kWh", "zone_cooling_kWh"]].sum().reset_index()
    rows = []
    for network, part in totals.groupby("network"):
        base = part[part.variant == "C0"]
        for item in part.itertuples():
            row = dict(network=network, variant=item.variant, heating_MWh=item.zone_heating_kWh / 1e3,
                       cooling_MWh=item.zone_cooling_kWh / 1e3)
            if not base.empty:
                row["heating_change_pct"] = (item.zone_heating_kWh / base.zone_heating_kWh.iloc[0] - 1) * 100
                row["cooling_change_pct"] = (item.zone_cooling_kWh / base.zone_cooling_kWh.iloc[0] - 1) * 100
            rows.append(row)
    pd.DataFrame(rows).to_csv(report / "example_change_vs_C0.csv", index=False)
    annual.to_csv(report / "example_annual.csv", index=False)
    capacity = pd.read_csv(run / "capacities.csv", dtype={"building_id": str})
    zones = capacity.groupby(["source", "variant"])[["Cm_MJ_K", "floor_area_m2"]].sum().reset_index()
    zones["Cm_kJ_K_m2"] = zones.Cm_MJ_K * 1e3 / zones.floor_area_m2
    zones.to_csv(report / "capacity_summary.csv", index=False)
    print(f"summary written to {report}")


if __name__ == "__main__":
    main()
