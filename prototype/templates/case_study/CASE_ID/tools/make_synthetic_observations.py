"""Turn the monthly results of forward runs into an observations CSV (synthetic twin test).

Used in step 5 of the case plan: a forward run with known parameters plays the
meter, and dt-calibrate must recover those parameters (or show that it cannot
tell them apart). The rows are labelled for a series whose source_type must be
``simulated`` in the configurations that read them; they are never measured data.

    python tools/make_synthetic_observations.py \
        --run outputs/truth_Y1/energy_monthly.csv --run outputs/truth_Y2/energy_monthly.csv \
        --building CASE01 --model Monthly_SS --representation native_single_zone \
        --column imported_natural_gas_kWh --series-id CASE01/gas \
        --split 2022=train --split 2023=validation --noise-pct 3 --seed 1 \
        --output data/synthetic_observations.csv

Interval stamps are local dates (month start, next month start), the format the
inverse, alignment and calibration readers accept. ``--noise-pct`` adds
independent Gaussian noise with that standard deviation (percent of each month);
0 gives the exact simulated values.
"""
import argparse
import csv
import random
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=Path, action="append", required=True, help="energy_monthly.csv of a forward run")
    parser.add_argument("--building", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--representation", required=True)
    parser.add_argument("--column", required=True)
    parser.add_argument("--series-id", required=True)
    parser.add_argument("--split", action="append", required=True, metavar="YEAR=SPLIT")
    parser.add_argument("--noise-pct", type=float, default=0.0)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise SystemExit(f"{args.output} exists; choose a new file")
    if args.noise_pct < 0 or (args.noise_pct > 0 and args.seed is None):
        raise SystemExit("--noise-pct must be >= 0 and needs --seed when > 0")
    splits = dict(item.split("=", 1) for item in args.split)
    rng = random.Random(args.seed)
    out = []
    for path in args.run:
        with path.open(encoding="utf-8", newline="") as stream:
            selected = [r for r in csv.DictReader(stream)
                        if r["building_id"] == args.building and r["model"] == args.model
                        and r["representation"] == args.representation]
        if len(selected) != 12:
            raise SystemExit(f"{path}: {len(selected)} monthly rows for the selection, 12 expected")
        for r in selected:
            year, month = (int(x) for x in r["period_id"].split("-"))
            if str(year) not in splits:
                raise SystemExit(f"no --split given for year {year}")
            value = float(r[args.column])
            if args.noise_pct:
                value = max(0.0, value * (1 + rng.gauss(0, args.noise_pct / 100)))
            end = f"{year + 1}-01-01" if month == 12 else f"{year}-{month + 1:02d}-01"
            out.append([args.series_id, f"{year}-{month:02d}-01", end, repr(value), splits[str(year)], "valid"])
    out.sort(key=lambda row: row[1])
    if len({row[1] for row in out}) != len(out):
        raise SystemExit("two runs cover the same month")
    with args.output.open("w", encoding="utf-8", newline="\n") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["series_id", "interval_start", "interval_end", "energy_kWh", "split", "quality"])
        writer.writerows(out)
    print(f"wrote {len(out)} monthly rows to {args.output}")


if __name__ == "__main__":
    main()
