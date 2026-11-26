# Case-study workflow: tabular forward model, monthly meter data, bridge calibration

DT-Prototype 0.7.0. Template: [`templates/case_study/CASE_ID/`](../templates/case_study/CASE_ID/README.md).
Dry runs (synthetic data): [bridge, 19 November 2026](../reports/case_template_bridge_dryrun_20261119/README.md)
and the earlier [signature route, 18 November 2026](../reports/case_template_dryrun_20261118/README.md).
Method: [calibration](calibration.md) (section "Bridge method") and the
[bridge calibration example](bridge_calibration_example.md).

This page replaces the case-study plan of 18 November 2026 (`case_study_plan_20261118.md`, kept
outside the repository in the project archive). It was moved into the repository on 25 November
2026 and updated to the current state: the bridge calibration (`method: "bridge"`) replaces the
signature route, both measured years are calibration periods, and the WP-C2 scale overrides are
available. No code changed with this page.

## 1. Goal and approach

New case studies are built from **essential building information** in tables (no GeoJSON
import), simulated with the existing engines, and calibrated against **two years of monthly
meter readings** with outdoor temperatures and system details. The workflow uses existing
commands only. The two helper scripts in the template folder only convert files.

The forward and inverse sides are kept consistent in four ways:

1. **Same weather on both sides.** The forward EPW and the inverse model's hourly CSV come from
   the same measured-year files.
2. **Same meter boundary.** Simulated and measured series are compared on the same carrier and
   boundary (for example `natural_gas_import`), never as useful demand against a meter.
3. **Same signature.** The 5P model is fitted to the measured data *and* to the uncalibrated
   simulation. The differences in its coefficients point to the parameters to calibrate.
4. **Chain proven before use.** A synthetic twin with known parameters is calibrated before any
   real data is used.

The bridge calibration then estimates the parameters with intervals and a joint region, tests
them on held-out months and normalises the result to a **reference year**:

- `calibration_Y1.json`: estimate on year 1, **all of year 2 held out**. This is the
  out-of-sample validation and the headline result.
- `calibration.json`: estimate on both years, with two holdout months, and the reference-year
  band. This is the final estimate.

## 2. One folder per case

Copy `templates/case_study/CASE_ID/` once per building to a **short path outside the
repository** (for example `C:\dtc\<case_id>`) and rename it. Long paths are disabled on the
development machine: in the dry run the all-engine run failed inside the repository's
`data/private/` with WinError 206. Building data and outputs then stay out of the repository.
All paths in the configurations are relative to the case folder.

```
<case_id>/
  case_intake.csv            essential information, source and confidence per field (64 fields)
  setup.json                 parametric building -> tabular geometry (dt-prepare); year-1 weather
  setup_reference.json       the calibration setup: same building, reference-year weather
  project_base.json, project_reference.json
  energy.json                carriers, technologies, services of the building
  libraries/                 envelopes.json, schedules.json, systems.json (one entry per case)
  weather_Y1.json, weather_Y2.json
  inverse_measured.json, inverse_simulated.json, inverse_reference.json
  calibration_Y1.json, calibration.json
  study_truth.json/.csv      synthetic twin (both measured years and the reference year)
  study_Y2.json/.csv, align_Y2.json   optional independent rerun of the year-2 score
  tools/epw_to_inverse_weather.py, tools/make_synthetic_observations.py
  data/  base.epw, station_Y1.csv, station_Y2.csv, observations.csv, reference_months.csv
  outputs/                   one subfolder per step (all commands refuse existing outputs)
```

The commands below use `$R` = repository root, `PY` = `venvs/main` interpreter and
`PYTHONPATH=$R/src` (source execution).

## 3. Step 0: data intake

Fill in `case_intake.csv`. Each value records its **source** (EPC, drawings, survey, bills, BMS,
TABULA/URBEM) and a **confidence** (high/medium/low). Fields with low confidence are the
candidates for calibration; fields with high confidence stay fixed. The rows `data_situation`
(weather source per year, reference year, missing months, actual heating season, changes between
years, sub-meters) and `calibration` (meter-efficiency uncertainty, meter reading uncertainty,
parameters per group, priors, holdout choice) feed step 6.

Rules for the data, all enforced by the readers:

| Data | Rule |
|---|---|
| Years | Two consecutive **non-leap** years. The engines build a non-leap year, so 2024 cannot be simulated as itself (limit G3) |
| Meter readings | kWh **consumed in the interval**, calendar months, local dates, end exclusive. Missing readings are left blank, never 0. Estimated bills get `quality = excluded`. A reading that crosses a month boundary is refused by `dt-align` (no prorating) |
| Gas units | Sm³ to kWh with the calorific basis (PCS or PCI) that matches the carrier factors in `energy.json`. Record which one |
| Meter content | List the end uses behind each meter. Cooking (and any other unmodelled use) must be estimated and subtracted, with the method recorded (limit G6) |
| Weather | **Hourly** temperature, relative humidity, global horizontal irradiance and wind for both years, from the nearest representative station. Record the station's clock (UTC, standard or civil) and whether stamps mark the start, end or instant of the hour. A year with only monthly mean temperatures is accepted by the bridge with Monthly_SS only, and flagged (limit G2) |
| Splits | `observations.csv`: `split = train` for year 1, `validation` for year 2. The bridge ignores `split` and uses `holdout_months` |

## 4. Step 1: forward model from tables

**Geometry.** For a rectangle, L, T, U, H or courtyard footprint, the parametric `building` in
`setup.json` is enough: footprint area, aspect ratio, number of floors, storey height,
orientation, zone count and the library keys. With `geometry_format: tabular`, `dt-prepare`
writes `buildings.csv`, `zones.csv` and `surfaces.csv`, which every engine reads. The dimensions
also remain available as calibration parameters. For an irregular plan, or for shared
(adiabatic) walls, write the three tables by hand or with the project workbook
(`dt-project-workbook`), one wall row per orientation. Keep the `building` block of `setup.json`
and `setup_reference.json` identical.

**Libraries.** Create one envelope, schedule and system entry per case. The template copies the
demonstration libraries only so that it runs; every value in them is illustrative. The
demonstration `residential` schedule has **zero DHW and zero mechanical ventilation**,
**appliances of about 0.5 MWh per month** for 1,020 m², and a 1.0 ach infiltration profile that
overrides the envelope value. A gas meter that also supplies DHW cannot be matched with these
values.

**Weather.**

```powershell
& $PY $R/runners/run_Weather_from_measured.py --config weather_Y1.json --output outputs/weather_Y1
& $PY $R/runners/run_Weather_from_measured.py --config weather_Y2.json --output outputs/weather_Y2
```

Read the timing diagnostic in `weather_report.json`: it recommends a time convention but never
switches by itself. Use the same convention in all configurations.

**Prepare and run.**

```powershell
& $PY $R/runners/run_Prepare.py --config setup.json --output outputs/prepared_Y1
& $PY $R/runners/run_Building_facts.py --config outputs/prepared_Y1/project.json --output outputs/facts_Y1
& $PY $R/runners/run_Energy_carriers.py --config outputs/prepared_Y1/project.json --energy-config outputs/prepared_Y1/energy.json --engine all --output outputs/forward_Y1_all
```

## 5. Step 2: verify the forward model (before looking at meter data)

| Check | How | Pass criterion (project choice) |
|---|---|---|
| Preflight | `prepare` runs it; `run_Preflight.py --kind project` for edited tables | `passed` |
| Geometry | `outputs/prepared_Y1/geometry/*.csv` against drawings: floor area, volume, wall area per orientation, roof, ground | Within the drawing tolerance. Note: `volume_m3` is gross (footprint × floors × storey height), net area applies `net_floor_coeff` |
| Envelope | `facts_Y1/building_facts.csv`: U per element, window area, `ua_envelope_W_K` | Matches the EPC or survey |
| Hand balance | (UA + 0.34 · n · V) × degree-hours of the heating season, minus gains, divided by the system efficiency | Order of magnitude of Monthly_SS heating. A factor above about 1.5 points to an input error |
| Engine spread | `energy_annual.csv` of `--engine all` | Within the known BESTEST spread; a large outlier points to an input or representation problem |
| End uses | Monthly DHW, appliances and fans in `energy_monthly.csv` against what the meters contain | Summer base load of the gas meter is about the DHW (+ cooking) share |

## 6. Step 3: inverse model on the measured data

```powershell
& $PY tools/epw_to_inverse_weather.py --epw outputs/weather_Y1/weather.epw 2022 --epw outputs/weather_Y2/weather.epw 2023 --weather-id station --output data/weather_hourly.csv
& $PY $R/runners/run_Preflight.py --kind inverse --config inverse_measured.json
& $PY $R/runners/run_Inverse_models.py --config inverse_measured.json --output outputs/inverse_measured
& $PY $R/runners/run_Measured_validation.py --results outputs/inverse_measured --policy <frozen policy>.json --report outputs/inverse_acceptance.json
```

- **Freeze the acceptance policy before the first fit.** Copy
  `configs/measured_acceptance_policy.json`, set the thresholds and record why.
- The helper builds the inverse weather from the same EPW files the forward model reads,
  converting hour-ending EPW stamps to interval-start stamps with the EPW's fixed offset. The
  clock in all configurations is then `{"convention": "standard", "timezone": "Etc/GMT-1"}`. Etc
  zones carry the inverted sign: Etc/GMT-1 means UTC+1.
- Physical reading of the 5P result:
  - base load × days ≈ the DHW + cooking share of the meter;
  - the heating change point is the balance temperature;
  - the slope is an *effective* H/η.

  On monthly data the slope also absorbs the gains and their correlation with temperature. In
  the dry run, slope × η was 1.36 × the envelope + infiltration H. Judge the slope in step 4
  against the simulation's own 5P, not in absolute terms.
- `opendsm_billing` can be added for irregular bills. It needs the OpenDSM worker
  (`venvs/opendsm`, `opendsm_python`).

## 7. Step 4: forward-inverse closure

```powershell
& $PY $R/runners/run_Inverse_models.py --config inverse_simulated.json --output outputs/inverse_simulated
```

The same 5P model is fitted to the **uncalibrated** simulated gas import (energy-run source,
`imported_natural_gas_kWh` with carrier and boundary given). Compare the coefficients with
step 3:

| Mismatch | Likely parameters |
|---|---|
| Heating slope | Infiltration, U-values (`opaque_u_scale`, `window_u_scale`), window area, system efficiency (`heating_generation_scale`) |
| Change point | Set point, internal gains (`electric_gains_scale`), solar gains |
| Base load | DHW (`dhw_scale`), cooking (not modelled), standby |

This comparison chooses the calibration parameters. Without priors, the bridge accepts at most
one parameter per group (H, balance, ventilation, base, meter).

## 8. Step 5: synthetic twin (checks the chain for this building)

```powershell
& $PY $R/runners/run_Study.py --config study_truth.json --output outputs/truth
& $PY tools/make_synthetic_observations.py --run <truth_Y1>/energy_monthly.csv --run <truth_Y2>/energy_monthly.csv --building CASE01 --model Monthly_SS --representation native_single_zone --column imported_natural_gas_kWh --series-id CASE01/gas --split 2022=train --split 2023=validation --noise-pct 3 --seed 1 --output data/synthetic_observations.csv
```

The `<truth_Y*>` folders are the `results` column of `outputs/truth/run_log.csv`; the
reference-year row gives the true normalised consumption. Run both calibrations against the
synthetic file, with `source_type: simulated` and `observations` changed in a copy, once with
`--noise-pct 0` and once with realistic noise.

Pass criteria:

- **Noise-free:** the true parameters are recovered (the chain is correct).
- **With noise:** the truth lies inside the joint 95 % region, and the reference-year band
  contains the true normalised consumption.

## 9. Step 6: bridge calibration, year-2 validation, reference year

```powershell
& $PY tools/epw_to_inverse_weather.py --epw data/base.epw 2025 --weather-id station --output data/weather_reference.csv
& $PY $R/runners/run_Inverse_models.py --config inverse_reference.json --output outputs/inverse_reference
& $PY $R/runners/run_Calibrate.py --config calibration_Y1.json --output outputs/calibration_Y1
& $PY $R/runners/run_Calibrate.py --config calibration.json --output outputs/calibration
```

`inverse_reference.json` predicts the 5P model of step 3 on the reference weather
(`data/reference_months.csv`; change its year if `project_reference.json` uses another one). It
is the input of `bridge.reference_check`, a cross-check of the normalisation.

Choices to make from the intake before running:

- `bridge.meter_efficiency_relative_sd` is required (no default).
- If the meter's reading uncertainty is known, set `"weighting": "wls_relative"` and
  `"relative_meter_sd"`. Otherwise keep `ols` (robust covariance by default).
- Without priors, at most one parameter per group. With independent evidence add
  `"prior": {"mean": ..., "sd": ...}` to a parameter. A set point from BMS or survey is the most
  effective evidence: infiltration and set point on one gas meter are strongly correlated.
- A year with only monthly mean temperatures: `{"year": ..., "weather": {"monthly_mean_csv":
  "data/monthly_temperature_Y.csv"}}` (Monthly_SS only; flagged).
- If the building or its use changed between the years, do not pool them in `calibration.json`.
- Set the acceptance before running. Guideline 14-2023 monthly limits are |NMBE| ≤ 5 % and
  CV(RMSE) ≤ 15 %.
- With two meters (gas and electricity): set appliance and lighting loads from the electricity
  meter first, because they are internal gains. Then calibrate the gas meter, and check both
  meters with `dt-align`. `dt-calibrate` takes one series.
- Budget: 3 engine runs per period plus the reference run (7 for two years with Monthly_SS);
  Dynamic_RC needs more (consistency step and one run per parameter for the band).

How to read the results (each file is in the output folder):

- `calibration_card.md` first: the data situation, the estimate with its 95 % intervals and joint
  region, the reference-year result with its band, the uncertainty budget and the checks.
- `calibration_Y1`: `holdout.json` (Guideline 14 on year 2) and `bridge/holdout_band.json`
  (year 2 against the model's own 95 % prediction band). This is the validation result.
- `calibration`: the final estimate and `bridge/reference_annual.json` (normalised meter energy
  and useful heat, with bands). Read the meter band for the normalised consumption and the
  useful-heat band for the demand. Report the parameters as **effective** values with their
  joint region, not as measured properties.
- `bridge/checks.json`: warnings never stop a run. `high_correlation` is expected with
  infiltration and set point on one gas meter (the data fix a combination of the two).
- Optional: `study_Y2` + `align_Y2` rerun the year-2 score independently (copy the year-1
  estimate into both rows of `study_Y2.csv`). In the dry run it equalled the bridge's
  `holdout.json` to 1e-12.

## 10. Step 7: evidence

For each case, keep a dated evidence folder beside the case (or, for synthetic or shareable
cases only, `reports/case_<id>_<date>/`). It holds:

- the intake sheet;
- the frozen acceptance policy;
- every manifest (they carry the input hashes);
- both calibration cards, `holdout.json`, `bridge/holdout_band.json` and
  `bridge/reference_annual.json`;
- the 5P coefficients from steps 3 and 4;
- the twin results;
- a short README with the decisions taken.

Building data stays outside the repository (`data/private/` is git-ignored, but too deep for
the development machine).

## 11. Dry-run results (synthetic)

Building: 300 m² × 4 floors, aspect ratio 1.5, 1981–1990 envelope, gas boiler. Weather: year 1 =
2022 from the Venice EPW, year 2 = 2023 the same + 1.0 K, reference year = the Venice EPW as
2025. Truth: 0.8 ach and 21.0 °C; "measured" gas from Monthly_SS with 3 % noise (seed 1).

| Run (bridge, 19 November) | Infiltration (ach) ± se | Set point (°C) ± se | Year-2 / holdout score | Reference-year meter energy error |
|---|---|---|---|---|
| Noise-free, both years | 0.80000 | 21.0000 | CV 0.00 % | 0.00 % |
| 3 %, both years, OLS | 0.848 ± 0.074 | 20.76 ± 0.41 | CV 5.52 %, NMBE −2.11 % | +0.57 % (truth in band) |
| 3 %, year 1, year 2 held out | 0.912 ± 0.122 | 20.41 ± 0.58 | **year 2: CV 4.24 %, NMBE −1.16 %** | +1.05 % (truth in band) |

What the dry runs show:

1. The chain is correct: noise-free recovery, exact year-1 reproduction.
2. On year 1 the bridge and the earlier signature route give the same estimate and year-2 score;
   the bridge adds the intervals, the joint region, the Type B efficiency term, the
   reference-year band and a holdout test that is meaningful with few months.
3. Two years narrow the estimate: standard errors fall by 30–40 %.
4. Infiltration and set point remain a combination (correlation −0.98). Report the joint region.
5. The generation-efficiency uncertainty dominates the useful-heat band (±5 % gives about ±10 %).
6. In the dry run the reference year is close to year 1; a real case should use a typical year
   (TMY) that differs from both measured years.

Details, configurations and saved outputs:
[bridge dry run](../reports/case_template_bridge_dryrun_20261119/README.md),
[signature dry run](../reports/case_template_dryrun_20261118/README.md).

## 12. Limits

| # | Limit | Status |
|---|---|---|
| G1 | `dt-calibrate` with the signature method works within one calendar year | **Resolved** by the bridge: several `periods` (one per measured year) and `holdout_months`. WP-C1 (multi-year calibration) is not needed |
| G2 | Hourly weather required by both models | Partly resolved: the bridge accepts monthly mean temperatures with Monthly_SS (flagged). Otherwise obtain hourly station data (for example from the regional ARPA network); invented hourly data would bias both models |
| G3 | Non-leap simulation years only | Open. Choose non-leap years; flag a proxy year otherwise. Proposed WP-C4 (leap years in every engine and BESTEST) is not planned |
| G4 | No scale factor for U-values, efficiency, appliances or DHW | **Resolved** by WP-C2: `opaque_u_scale`, `window_u_scale`, `electric_gains_scale`, `dhw_scale`, `heating_generation_scale`, and `ventilation_flow_scale` (see the [decision log](decision_log.md), 18 November 2026) |
| G5 | One WWR for all external walls | Open. Area-weighted WWR; record per façade. Proposed WP-C3 (WWR per orientation) |
| G6 | Cooking and other unmodelled uses sit in the measured base load | Estimate and subtract before alignment; record the method |
| G7 | Month-crossing readings refused | Calendar-month readings for calibration; irregular bills only with `opendsm_billing` |
| G8 | Case folders must sit on a short path (long paths disabled) | `C:\dtc\<case>`, or enable Windows long paths (system setting, the owner's decision) |

## 13. Decisions for the first real case

1. Acceptance thresholds: Guideline 14-2023 monthly (5 % / 15 %) for year 2, and whether the two
   in-year holdout months of `calibration.json` count at all.
2. Which parameters are calibration targets and which must come from independent evidence or
   enter as priors.
3. The value of `meter_efficiency_relative_sd` and, if known, the meter reading uncertainty.
4. The reference year (a TMY that differs from both measured years) and where the real case
   folders and their evidence live (outside the repository, short path).

## 14. Several cases

Use one folder per building with the same structure. A portfolio summary can be one CSV built
from each case's year-2 `holdout.json`, `reference_annual.json` and calibrated values. Keep cases
independent: no shared libraries between buildings unless the entries are truly common
archetypes, recorded as such in the intake.
