# Measured-year weather

`dt-weather-from-measured` turns an hourly weather-station CSV into an EPW file that the
engines read unchanged (the 8760-hour contract of `common/preprocessing/weather.py`), so a
building can be simulated in the year its meters were read. It also reports a solar timing
diagnostic for the conversion, or for any EPW. Added on 15 November 2026 (WP10).

```bash
dt-weather-from-measured --config station_2023.json --output outputs/weather_2023
dt-weather-from-measured --diagnose data/examples/ITA_Venezia-Tessera.161050_IGDG.epw
```

(`runners/run_Weather_from_measured.py` is the same command without installation.) The
output folder holds `weather.epw`, `weather_report.json` and `manifest.json`.

## Input CSV

| Column | Unit | |
|---|---|---|
| `time` | ISO 8601 | Offset stamps, or naive stamps read in the clock's time zone |
| `temperature_C` | °C | required |
| `relative_humidity_pct` | % | required, above 0 |
| `ghi_Wm2` | W/m² | required, global horizontal, hour mean |
| `wind_speed_m_s` | m/s | required |
| `dni_Wm2`, `dhi_Wm2` | W/m² | optional, both or neither |
| `pressure_Pa` | Pa | optional; copied from the base EPW when absent |

A blank cell is a missing value; anything else must be a number inside the bounds of the
EPW reader. Unknown columns are refused.

## Configuration (schema 1.0)

```json
{
  "schema_version": "1.0",
  "measured_csv": "station_2023.csv",
  "base_epw": "../data/examples/ITA_Venezia-Tessera.161050_IGDG.epw",
  "year": 2023,
  "clock": {"convention": "civil", "timezone": "Europe/Rome"},
  "timestamp_convention": "interval_end",
  "time_shift_min": 0,
  "max_gap_hours": 3,
  "irradiance": {"split_model": "erbs", "min_sun_elevation_deg": 5, "max_clearness_index": 1.0}
}
```

An unfilled copy is `configs/measured_weather_template.json`; replace the paths of the
station CSV and the base EPW before running it.

| Field | Meaning |
|---|---|
| `clock` | As in the inverse layer: `standard` or `utc` with a fixed-offset zone, or `civil` with an IANA zone (ambiguous and missing civil hours are refused) |
| `timestamp_convention` | Which instant a value represents: `interval_end` (the hour ending at the stamp, as in EPW; default), `interval_start`, `instantaneous` |
| `time_shift_min` | Any further offset, in whole minutes |
| `max_gap_hours` | Required. Runs of missing hours up to this length are filled linearly and counted; a longer run, or one at the start or end of the year, stops the conversion |
| `irradiance` | Used only when direct and diffuse are absent |

Times are converted to the local standard time of the base EPW. EPW hours are hour means
centred at HH:30, where the engines place the sun, so after the convention and the shift
every value must fall on a half hour; on-the-hour instantaneous samples therefore need
`time_shift_min` of +30 or −30, which is the user's choice. Rows outside `year` are left
out and counted; in a leap year 29 February is dropped and counted. The engines need a
non-leap `calendar_year`, so a leap measured year cannot be simulated as that year.

## Splitting global irradiance (`erbs`)

Erbs, Klein and Duffie (1982), the hourly diffuse fraction as a function of the clearness
index k_t = G ÷ (G_on · sin h):

| k_t | G_d ÷ G |
|---|---|
| ≤ 0.22 | 1 − 0.09 k_t |
| 0.22 to 0.80 | 0.9511 − 0.1604 k_t + 4.388 k_t² − 16.638 k_t³ + 12.336 k_t⁴ |
| > 0.80 | 0.165 |

h is the sun elevation at the hour centre from `solar_position` (the engines' own sun
position); G_on is the extraterrestrial normal irradiance, 1367 W/m² times Spencer's (1971)
eccentricity factor. Direct normal = (G − G_d) ÷ sin h, capped at G_on, with the diffuse
part taking the remainder, so direct on horizontal + diffuse = global at every hour. Below
`min_sun_elevation_deg` (default 5°, at least 1° because the engines ignore beam radiation
at or below 1°) all global is diffuse. k_t above `max_clearness_index` (default 1.0) is
clipped for the correlation and counted. The report counts the low-sun, clipped and capped
hours. Other split models can be added by name.

## Solar timing diagnostic

The closure ratio (direct normal · sin h + diffuse) ÷ global, for morning and afternoon
hours separately (sun above 5°, global at least 20 W/m²), and the centroid of global
irradiance relative to solar noon, in minutes. `--diagnose` reports both for shifts of the
sun time of −60 to +60 minutes against the reader's convention. A morning/afternoon
asymmetry in closure means the file's direct and diffuse were derived with another time
convention; a centroid far from zero means the global irradiance itself is shifted (the
climate's own morning/afternoon asymmetry also moves it a little).

For a conversion the report compares the three conventions, by closure when direct and
diffuse are measured and by the centroid otherwise (a split closes by construction), and
names the recommended one. **It never switches by itself**: the file is written with the
chosen convention.

| File | Closure at no shift (morning / afternoon) | Best shift by closure | Centroid at no shift |
|---|---|---|---|
| Venice example (`IGDG`) | 0.971 / 1.034 | +30 min (1.000 / 1.000) | −5.8 min |
| `DRYCOLDTMY.epw` (BESTEST) | 1.075 / 0.943 | −30 min (1.000 / 1.001) | −4.6 min |

Both files have global irradiance centred on solar noon under the reader's convention;
their direct and diffuse columns were derived with a sun half an hour later (Venice) or
earlier (DRYCOLD).

## Other EPW fields

The header lines and every field the station does not measure (wind direction, sky cover,
illuminance, infrared radiation, precipitation, ...) are copied from `base_epw` and listed
in `fields_copied_from_base_epw` of the report; the comment line 2 and the start weekday of
the data period are rewritten. The dew point is derived from temperature and humidity with
the saturation pressure of `preprocessing/weather.py`; no engine reads it. The EPW reader
itself does no gap filling (see [data contracts](data_contracts.md)); filling happens only
here, before the EPW is written, and is counted.

## In a recipe

A `weather` stage runs this command; an `energy` stage can use its file through `bind`:

```json
{"id": "weather", "type": "weather", "config": "station_2023.json"},
{"id": "forward", "type": "energy", "config": "example.json", "energy_config": "energy_example.json",
 "bind": {"inputs.weather_epw": "@weather/weather.epw"}}
```

See [recipes](recipes.md) and, for the comparison with meters, the performance-gap section
of the [KPI layer](kpi_layer.md).
