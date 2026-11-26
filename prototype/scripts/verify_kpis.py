"""Independent check of a dt-kpi result.

Recomputes the calculated KPIs of the repository catalogue (energy, E12, paired
savings and facts; not asset, recorded or compliance rows) by a second, direct
pandas path and compares it with ``kpis.csv``. The second path does
not import ``dt_prototype.postprocessing`` and reads different files: the
annual tables the energy workflow writes itself (``energy_annual.csv``,
``service_annual.csv`` with its ``effective_performance``), the run manifest
and ``building_facts.csv``. The KPI layer instead sums ``energy_monthly.csv``
and ``service_monthly.csv``, so agreement checks both the arithmetic and the
monthly-to-annual aggregation. Formulas are written out below, one per KPI.

Usage::

    python scripts/verify_kpis.py --settings <kpi_settings.json> --kpis <dt-kpi output> [--output report.json]

Exit code 0 when every expected row is present, no unexpected row exists and
every value agrees within the relative tolerance (default 1e-9).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

AREA = "net_conditioned_area_m2"
ANNUAL = {  # (kpi_id, variant) -> (numerator, denominator: "area" or a column, factor, boundary label)
    ("E1", "imported_carriers"): ("total_imported_carrier_kWh", "area", 1.0, "imported_carriers"),
    ("E13", "total"): ("import_primary_total_kWh", "area", 1.0, "imported_primary_energy"),
    ("E13", "nonrenewable"): ("import_primary_nonrenewable_kWh", "area", 1.0, "imported_primary_energy"),
    ("E13", "renewable"): ("import_primary_renewable_kWh", "area", 1.0, "imported_primary_energy"),
    ("E13", "net_total"): ("net_primary_total_kWh", "area", 1.0, "net_primary_energy"),
    ("C1", "imported"): ("import_carbon_kgCO2e", "area", 1.0, "imported_carriers"),
    ("C1", "net"): ("net_carbon_kgCO2e", "area", 1.0, "net_carriers"),
    ("EC1", "imported"): ("import_energy_cost", "area", 1.0, "imported_carriers"),
    ("EC1", "net"): ("net_energy_cost", "area", 1.0, "net_carriers"),
    ("E9", "pv_self_consumption"): ("pv_self_consumed_kWh", "pv_generation_kWh", 100.0, "pv_generation"),
    ("R4", "electricity"): ("grid_import_kWh", "gross_electricity_kWh", 100.0, "electricity_grid_import"),
}
SERVICE = {("E15", "scop"): ("zone_heating", "ahu_heating"), ("E15", "seer"): ("zone_cooling", "ahu_cooling")}
# Paired savings: (kpi_id, variant) -> (energy_annual column, "percent" or "absolute", boundary label)
PAIRED = {
    ("E3", "simulated_pair"): ("total_imported_carrier_kWh", "percent", "imported_carriers"),
    ("E13", "reduction"): ("import_primary_total_kWh", "percent", "imported_primary_energy"),
    ("EC1", "reduction"): ("import_energy_cost", "percent", "imported_carriers"),
    ("C4", "simulated_pair"): ("import_carbon_kgCO2e", "absolute", "imported_carriers"),
}
HEAT_SERVICES = ("zone_heating", "ahu_heating", "dhw")
FACTS = {("E14", f"{element}_{stat}"): f"u_{stat}_{element}_W_m2K"
         for element in ("wall", "roof", "window", "floor") for stat in ("mean", "max")}


def _resolve(base: Path, value: str) -> Path:
    return (base / value).resolve()


def expected_rows(settings_path: Path) -> list[dict]:
    """Every KPI row the active catalogue should produce, computed directly."""
    settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
    base = settings_path.parent
    facts = pd.read_csv(_resolve(base, settings["sources"]["facts"]), dtype=str, keep_default_na=False)
    facts = facts[facts.zone_id == ""].assign(value=lambda f: f.value.astype(float))
    area = facts[facts.fact_id == AREA].set_index("building_id").value
    price = settings.get("carbon_price_per_kgCO2e")
    rows = []

    def add(kpi, scope, building, run, model, representation, resolution, period, value, boundary=""):
        rows.append(dict(kpi_id=kpi[0], variant=kpi[1], scope=scope, building_id=building, source_run_id=run,
                         model=model, representation=representation, resolution=resolution, period=period,
                         boundary_id=boundary, expected=value, baseline_run_id=""))

    for run in settings["sources"].get("energy_runs", []):
        folder = _resolve(base, run["results"])
        reps = set(run["representations"])
        annual = pd.read_csv(folder / "energy_annual.csv", dtype={"building_id": str, "year": str},
                             keep_default_na=False)
        annual = annual[(annual.model == run["model"]) & annual.representation.isin(reps)]
        annual = annual.assign(area=annual.building_id.map(area)).sort_values("building_id")
        portfolio_rep = "|".join(sorted(annual.representation.unique()))
        for kpi, (column, denominator, factor, label) in ANNUAL.items():
            for year, part in annual.groupby("year"):
                den = part.area if denominator == "area" else part[denominator]
                for row, d in zip(part.itertuples(), den):
                    add(kpi, "building", row.building_id, run["run_id"], row.model, row.representation,
                        row.resolution, year, factor * getattr(row, column) / d if d > 0 else np.nan, label)
                total = den.sum()
                add(kpi, "portfolio", "", run["run_id"], part.model.iloc[0], portfolio_rep, part.resolution.iloc[0],
                    year, factor * part[column].sum() / total if total > 0 else np.nan, label)
        if price is not None:
            for year, part in annual.groupby("year"):
                for row in part.itertuples():
                    add(("EC6", "imported"), "building", row.building_id, run["run_id"], row.model, row.representation,
                        row.resolution, year, row.import_carbon_kgCO2e * price, "imported_carriers")
                add(("EC6", "imported"), "portfolio", "", run["run_id"], part.model.iloc[0], portfolio_rep,
                    part.resolution.iloc[0], year, part.import_carbon_kgCO2e.sum() * price, "imported_carriers")
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        kwp = {str(b["building_id"]): float(b["pv_capacity_kWp"]) for b in manifest["buildings"]}
        for year, part in annual.groupby("year"):
            for row in part.itertuples():
                add(("E16", "pv_density"), "building", row.building_id, run["run_id"], row.model, row.representation,
                    row.resolution, year, 1000 * kwp[row.building_id] / row.area)
            add(("E16", "pv_density"), "portfolio", "", run["run_id"], part.model.iloc[0], portfolio_rep,
                part.resolution.iloc[0], year, 1000 * sum(kwp[b] for b in part.building_id) / part.area.sum())
        service = pd.read_csv(folder / "service_annual.csv", dtype={"building_id": str, "year": str},
                              keep_default_na=False)
        service = service[(service.model == run["model"]) & service.representation.isin(reps)
                          & (service.carrier == "electricity")]
        for kpi, services in SERVICE.items():
            part = service[service.service.isin(services)]
            for row in part.itertuples():
                boundary = f"service={row.service}|technology={row.technology}|carrier={row.carrier}"
                value = row.effective_performance if row.delivered_kWh > 0 else np.nan
                add(kpi, "building", row.building_id, run["run_id"], row.model, row.representation, row.resolution,
                    row.year, float(value), boundary)
            for (year, s, t, c), group in part.groupby(["year", "service", "technology", "carrier"]):
                boundary = f"service={s}|technology={t}|carrier={c}"
                delivered = group.delivered_kWh.sum()
                add(kpi, "portfolio", "", run["run_id"], group.model.iloc[0],
                    "|".join(sorted(group.representation.unique())), group.resolution.iloc[0], year,
                    group.generator_output_kWh.sum() / delivered if delivered > 0 else np.nan, boundary)
    rows += _renewable_and_paired(settings, base)
    for kpi, fact in FACTS.items():
        for building in sorted(area.index):
            value = facts[(facts.building_id == building) & (facts.fact_id == fact)].value
            add(kpi, "building", building, "facts", "", "", "static", "",
                float(value.iloc[0]) if len(value) else np.nan)
    return rows


def _annual(folder: Path, run: dict) -> pd.DataFrame:
    annual = pd.read_csv(folder / "energy_annual.csv", dtype={"building_id": str, "year": str}, keep_default_na=False)
    keep = (annual.model == run["model"]) & annual.representation.isin(set(run["representations"]))
    return annual[keep].sort_values("building_id")


def _renewable_and_paired(settings: dict, base: Path) -> list[dict]:
    """E12 (both methods) and the paired savings, from energy_annual.csv and service_annual.csv."""
    rows = []
    share = settings.get("renewable_share") or {}
    methods, technologies = share.get("methods", []), set(share.get("ambient_heat_technologies", []))
    runs = {run["run_id"]: run for run in settings["sources"].get("energy_runs", [])}

    def add(kpi, scope, building, run_id, model, representation, resolution, period, value, baseline="", label=""):
        rows.append(dict(kpi_id=kpi[0], variant=kpi[1], scope=scope, building_id=building, source_run_id=run_id,
                         model=model, representation=representation, resolution=resolution, period=period,
                         boundary_id=label, expected=value, baseline_run_id=baseline))

    for run_id, run in runs.items():
        folder = _resolve(base, run["results"])
        annual = _annual(folder, run)
        service = pd.read_csv(folder / "service_annual.csv", dtype={"building_id": str, "year": str},
                              keep_default_na=False)
        service = service[(service.model == run["model"]) & service.representation.isin(set(run["representations"]))
                          & service.service.isin(HEAT_SERVICES) & service.technology.isin(technologies)]
        ambient = (service.generator_output_kWh - service.delivered_kWh).clip(lower=0).groupby(
            service.building_id).sum()
        annual = annual.assign(ambient=annual.building_id.map(ambient).fillna(0.0))
        on_site = annual.pv_self_consumed_kWh + annual.solar_thermal_used_kWh
        terms = {
            "on_site_share": (on_site, annual.total_imported_carrier_kWh + on_site),
            "iso52000_rer": (annual.import_primary_renewable_kWh + on_site + annual.ambient,
                             annual.import_primary_renewable_kWh + on_site + annual.ambient
                             + annual.import_primary_nonrenewable_kWh),
        }
        representation = "|".join(sorted(annual.representation.unique()))
        for method in methods:
            num, den = terms[method]
            for row, n, d in zip(annual.itertuples(), num, den):
                add(("E12", method), "building", row.building_id, run_id, row.model, row.representation,
                    row.resolution, row.year, 100 * n / d if d > 0 else np.nan)
            add(("E12", method), "portfolio", "", run_id, annual.model.iloc[0], representation,
                annual.resolution.iloc[0], annual.year.iloc[0], 100 * num.sum() / den.sum() if den.sum() > 0 else np.nan)
    for pair in settings["sources"].get("pairs", []):
        before = _annual(_resolve(base, runs[pair["baseline"]]["results"]), runs[pair["baseline"]]).set_index(
            "building_id")
        after = _annual(_resolve(base, runs[pair["alternative"]]["results"]), runs[pair["alternative"]]).set_index(
            "building_id").loc[before.index]
        for kpi, (column, output, label) in PAIRED.items():
            b, a = before[column], after[column]
            values = 100 * (b - a) / b.where(b > 0) if output == "percent" else b - a
            for building, value in values.items():
                add(kpi, "building", building, pair["alternative"], after.model[building],
                    after.representation[building], after.resolution[building], after.year[building], float(value),
                    pair["baseline"], label)
            total = b.sum() - a.sum()
            value = 100 * total / b.sum() if output == "percent" else total
            add(kpi, "portfolio", "", pair["alternative"], after.model.iloc[0],
                "|".join(sorted(after.representation.unique())), after.resolution.iloc[0], after.year.iloc[0],
                float(value), pair["baseline"], label)
    return rows


def verify(settings_path: Path, kpi_dir: Path, tolerance: float = 1e-9) -> dict:
    expected = pd.DataFrame(expected_rows(settings_path))
    kpis = pd.read_csv(kpi_dir / "kpis.csv", dtype=str, keep_default_na=False)
    checked = set(zip(expected.kpi_id, expected.variant))
    kpis = kpis[[pair in checked for pair in zip(kpis.kpi_id, kpis.variant)]]
    kpis = kpis.assign(value=pd.to_numeric(kpis.value.replace("", np.nan)))
    keys = ["kpi_id", "variant", "scope", "building_id", "source_run_id", "model", "representation", "resolution",
            "period", "boundary_id", "baseline_run_id"]
    merged = expected.merge(kpis, on=keys, how="outer", indicator=True, validate="one_to_one")
    missing = merged[merged._merge == "left_only"][keys].to_dict("records")
    unexpected = merged[merged._merge == "right_only"][keys].to_dict("records")
    both = merged[merged._merge == "both"]
    a, b = both.expected.to_numpy(float), both.value.to_numpy(float)
    blank_mismatch = int((np.isnan(a) != np.isnan(b)).sum())
    finite = ~np.isnan(a) & ~np.isnan(b)
    relative = np.abs(a[finite] - b[finite]) / np.maximum(np.abs(a[finite]), 1e-300)
    worst = {}
    for (kpi, variant), group in both[finite].assign(rel=relative).groupby(["kpi_id", "variant"]):
        worst[f"{kpi}:{variant}"] = dict(rows=int(len(group)), max_relative_difference=float(group.rel.max()))
    failed = int((relative > tolerance).sum())
    status = "passed" if not missing and not unexpected and not blank_mismatch and not failed else "failed"
    return dict(status=status, tolerance=tolerance, rows_compared=int(len(both)), rows_blank_in_both=int(
        (np.isnan(a) & np.isnan(b)).sum()), values_outside_tolerance=failed, blank_mismatches=blank_mismatch,
        missing_rows=missing, unexpected_rows=unexpected,
        max_relative_difference=float(relative.max()) if relative.size else 0.0, per_kpi=worst)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Recompute dt-kpi values by a direct second path")
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--kpis", type=Path, required=True, help="dt-kpi output directory")
    parser.add_argument("--tolerance", type=float, default=1e-9)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = verify(args.settings.resolve(), args.kpis.resolve(), args.tolerance)
    if args.output:
        if args.output.exists():
            parser.error(f"Refusing to overwrite {args.output}")
        args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "per_kpi"}, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
