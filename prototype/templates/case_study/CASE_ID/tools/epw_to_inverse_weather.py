"""Write the hourly weather CSV of the inverse layer from the measured-year EPW files.

The forward model reads ``outputs/weather_Y*/weather.epw`` (written by
dt-weather-from-measured, gaps filled, local standard time). Deriving the
inverse weather from the same files makes the forward and inverse models see
the same temperatures and the same clock.

EPW hour h (1..24) is the hour ending at h, local standard time; the inverse
contract wants interval-start stamps, so the stamp is (h - 1):00 with the EPW's
fixed UTC offset (LOCATION field 9). Use clock {"convention": "standard",
"timezone": "Etc/GMT-<offset>"} in the inverse, calibration and alignment
configurations (Etc/GMT-1 for UTC+1: the sign of Etc zones is inverted).

    python tools/epw_to_inverse_weather.py --epw outputs/weather_Y1/weather.epw 2022 \
        --epw outputs/weather_Y2/weather.epw 2023 --weather-id station --output data/weather_hourly.csv
"""
import argparse
import csv
import datetime as dt
from pathlib import Path


def rows(path: Path, year: int, weather_id: str):
    with path.open(encoding="latin-1", newline="") as stream:
        lines = list(csv.reader(stream))
    offset_h = float(lines[0][8])
    if offset_h != int(offset_h):
        raise ValueError(f"{path}: non-integer UTC offset {offset_h} is not supported")
    tz = dt.timezone(dt.timedelta(hours=int(offset_h)))
    data = lines[8:]
    if len(data) != 8760:
        raise ValueError(f"{path}: {len(data)} data rows, 8760 expected (non-leap year)")
    start = dt.datetime(year, 1, 1, tzinfo=tz)
    for i, record in enumerate(data):
        month, day, hour = int(record[1]), int(record[2]), int(record[3])
        stamp = dt.datetime(year, month, day, tzinfo=tz) + dt.timedelta(hours=hour - 1)
        if stamp != start + dt.timedelta(hours=i):
            raise ValueError(f"{path}: row {i + 9} is {month}/{day} {hour}, not consecutive")
        yield [weather_id, stamp.isoformat(), record[6], record[13]]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--epw", nargs=2, action="append", required=True, metavar=("PATH", "YEAR"))
    parser.add_argument("--weather-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise SystemExit(f"{args.output} exists; choose a new file")
    pairs = sorted(((int(y), Path(p)) for p, y in args.epw))
    years = [y for y, _ in pairs]
    if len(set(years)) != len(years) or years != list(range(years[0], years[0] + len(years))):
        raise SystemExit("--epw years must be distinct and consecutive")
    with args.output.open("w", encoding="utf-8", newline="\n") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["weather_id", "time", "temperature_C", "ghi_Wm2"])
        count = 0
        for year, path in pairs:
            for row in rows(path, year, args.weather_id):
                writer.writerow(row)
                count += 1
    print(f"wrote {count} hourly rows for {years} to {args.output}")


if __name__ == "__main__":
    main()
