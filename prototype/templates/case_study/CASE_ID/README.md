# CASE_ID: case-study template

Workflow and rationale: [`docs/case_study_workflow.md`](../../../docs/case_study_workflow.md).
Bridge method: `docs/calibration.md` (section "Bridge method") and
`docs/bridge_calibration_example.md`. This folder is one case; copy it once per building and
rename it.

Updated on 19 November 2026 for the bridge calibration (`method: "bridge"`): both measured
years are calibration periods, and the result is normalised to a reference year. Dry run:
[`reports/case_template_bridge_dryrun_20261119/`](../../../reports/case_template_bridge_dryrun_20261119/README.md).
The signature route of 18 November is kept in
`reports/case_template_dryrun_20261118/configs/` and in the backup
`backups/case_study_templates_before_s10_20261119.zip` (outside the repository). Moved into the
repository from `case_study_templates_20261118/CASE_ID/` on 25 November 2026, files unchanged
apart from this paragraph.

1. Copy the folder to a **short path** (for example `C:\dtc\<case_id>`): long paths are
   disabled on this machine and the all-engine run creates deep folders.
2. Fill `case_intake.csv`, then the files below. Every `REPLACE_WITH_...`, every number in
   `setup.json`, the libraries and `energy.json` are placeholders from the demonstration data.
   Keep the `building` block of `setup.json` and `setup_reference.json` identical.
3. Put in `data/`: `base.epw` (nearest EPW; also the reference year unless another typical year
   is chosen), `station_Y1.csv`, `station_Y2.csv` (hourly), `observations.csv` (monthly meter
   readings, both years, `split` = train for Y1 and validation for Y2; the bridge ignores
   `split` and uses `holdout_months`). `reference_months.csv` lists the reference-year months
   for the 5P prediction; change its year if `project_reference.json` uses another one.

| File | Command | Step |
|---|---|---|
| `weather_Y1.json`, `weather_Y2.json` | `run_Weather_from_measured.py` | 1 |
| `setup.json` (+ `project_base.json`, `energy.json`, `libraries/`) | `run_Prepare.py`, `run_Building_facts.py`, `run_Energy_carriers.py --engine all` | 1-2 |
| `tools/epw_to_inverse_weather.py` | `data/weather_hourly.csv` from the two measured EPW files; `data/weather_reference.csv` from the reference EPW | 3 |
| `inverse_measured.json` | `run_Inverse_models.py`, then `run_Measured_validation.py` | 3 |
| `inverse_simulated.json` | `run_Inverse_models.py` (5P of the uncalibrated model) | 4 |
| `study_truth.json/.csv`, `tools/make_synthetic_observations.py` | synthetic twin (both measured years and the reference year) | 5 |
| `inverse_reference.json` | `run_Inverse_models.py` (the 5P of step 3 predicted on the reference year: the cross-check) | 6 |
| `setup_reference.json` (+ `project_reference.json`) | the setup of both calibrations: its weather is the reference year | 6 |
| `calibration_Y1.json` | `run_Calibrate.py`: estimate on year 1, **year 2 held out** (out-of-sample test) | 6 |
| `calibration.json` | `run_Calibrate.py`: estimate on both years, reference-year band, card | 6 |
| `study_Y2.json/.csv`, `align_Y2.json` | optional: independent rerun of the year-2 score with `run_Study.py` + `run_Align.py` | 6 |

Step 6 commands (after steps 1-5; `$R` = repository root, `PY` = `venvs/main` interpreter,
`PYTHONPATH=$R/src`):

```powershell
& $PY tools/epw_to_inverse_weather.py --epw data/base.epw 2025 --weather-id station --output data/weather_reference.csv
& $PY $R/runners/run_Inverse_models.py --config inverse_reference.json --output outputs/inverse_reference
& $PY $R/runners/run_Calibrate.py --config calibration_Y1.json --output outputs/calibration_Y1
& $PY $R/runners/run_Calibrate.py --config calibration.json --output outputs/calibration
```

How to read the results (each file is in the output folder):

- `calibration_card.md` first: the data situation, the estimate with its 95 % intervals and
  joint region, the reference-year result with its band, the uncertainty budget and the checks.
- `calibration_Y1`: `holdout.json` (Guideline 14 on year 2) and `bridge/holdout_band.json`
  (year 2 against the model's own 95 % prediction band). This is the validation result.
- `calibration`: the final estimate and `bridge/reference_annual.json` (normalised meter energy
  and useful heat, with bands). Read the meter band for the normalised consumption and the
  useful-heat band for the demand. Report the parameters as effective values with their joint
  region, not as measured properties.
- `bridge/checks.json`: warnings never stop a run. `high_correlation` is expected with
  infiltration and set point on one gas meter (the data fix a combination of the two).

Choices to make from the intake before running (rows `data_situation` and `calibration`):

- `bridge.meter_efficiency_relative_sd` is required (no default).
- If the meter's reading uncertainty is known, set `"weighting": "wls_relative"` and
  `"relative_meter_sd"`. Otherwise keep `ols` (robust covariance by default).
- Without priors, at most one parameter per group (H, balance, ventilation, base, meter).
  With independent evidence add `"prior": {"mean": ..., "sd": ...}` to a parameter.
- A year with only monthly mean temperatures: `{"year": ..., "weather": {"monthly_mean_csv":
  "data/monthly_temperature_Y.csv"}}` (Monthly_SS only; flagged).
- If the building or its use changed between the years, do not pool them in `calibration.json`.
- Budget: 3 engine runs per period plus the reference run (7 for two years with Monthly_SS);
  Dynamic_RC needs more (consistency step and one run per parameter for the band).

`data/` and `outputs/` hold building data: keep the case outside the repository, at the
short path of step 1 (the repository's git-ignored `data/private/` is too deep: the
all-engine run failed there with WinError 206 in the dry run). The configuration paths are
relative to this folder.
