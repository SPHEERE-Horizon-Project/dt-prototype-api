# Bridge calibration: worked example

Added on 19 November 2026 (session 5 of the bridge plan). It runs the full chain of the
[bridge method](calibration.md#bridge-method) on a case with a known answer and shows how to
read the calibration card. Everything is synthetic: no measured building is involved.

The script is `reports/bridge_b6_b7_20261119/worked_example.py`; its outputs (summary and card)
are in the same folder. To rerun it (about two minutes):

```
python reports/bridge_b6_b7_20261119/worked_example.py outputs/worked_example
```

## The case

- Building: the parametric example (`configs/parametric_example.json`: three zones, gas boiler,
  an AHU in the services zone).
- Truth: infiltration 0.8 ach, heating set point 21.0 °C.
- Measured years: 2021 and 2022, seeded perturbations of the example EPW (monthly and daily
  temperature anomalies, monthly solar factors). Gas meter with 3 % seeded noise per month.
- Holdout: 2022-11 and 2022-12.
- Reference year: the setup's own weather (example EPW, 2023), on which nothing was measured.
- Cross-check: a `dt-inverse-models` 5p_monthly fit on the two measured years, predicted on the
  reference-year weather (`operation: predict`).

The calibration configuration is the one in [calibration.md](calibration.md#configuration),
with `periods` for 2021 and 2022, the two parameters, `meter_efficiency_relative_sd: 0.05`
and `reference_check` pointing at the inverse prediction.

## Results

| Quantity | Truth | Bridge estimate | 95 % interval |
|---|---|---|---|
| Infiltration (ach) | 0.8 | 0.773 | 0.705–0.840 (statistical) |
| Heating set point (°C) | 21.0 | 21.20 | 20.68–21.72 (statistical) |
| Holdout (Guideline 14 limits of the case) | | accepted | |

Type B half-ranges for a ±5 % generation efficiency: 0.11 ach and 0.23 °C.

Reference year (2023):

| Quantity | Truth | Calibrated simulation | Statistical 95 % | Meter efficiency u (1 sd) | Combined 95 % |
|---|---|---|---|---|---|
| Gas meter (kWh) | 274 917 | 274 931 | 272 249–277 613 | 4 | 272 249–277 613 |
| Useful heating (kWh) | | 204 028 | 202 060–205 995 | 10 190 | 181 237–226 818 |
| H at full availability (W/K) | | 3 393 | 3 271–3 516 | 206 | |
| Balance temperature (°C) | | 19.52 | 19.02–20.02 | 0.15 | |

Cross-check: the 5P model gives 271 150 kWh, 1.4 % below the truth and the calibrated
simulation. The 5P prediction carries no uncertainty of its own, so the test uses the bridge
uncertainty alone (limit 2 359 kWh) and reports **inconsistent**.

## Reading the card

`calibration_card.md` (and its JSON twin) is in the output root. Section by section:

1. **Data.** Which years, which weather source (an approximated year is marked), how many
   months were used and why the others were not (`holdout`, `partial_operation`,
   `independent_of_parameters`, `not_measured`), and the identifiable groups. Here 12 of 24
   months are used: the summer months do not depend on the two parameters, and October of
   each year is a partial heating month.
2. **Parameters.** The estimate with its marginal interval. A wide or shrunk interval (with
   priors) shows how much came from the data. The joint region says which combination the
   data fix. Here the correlation is -0.97: a higher set point with a lower infiltration fits
   almost as well. The long half-axis (0.68, mostly set point, infiltration falling as it
   rises) is that combination.
3. **Lumped values.** H, balance temperature and useful gains on the reference year. These are
   what the meter actually determines. The individual parameters are one way of splitting
   them.
4. **Reference-year result.** The normalised consumption with its band.
   - The meter-energy band is narrow and almost independent of the generation efficiency
     (4 kWh), because the calibration reproduces the measured consumption whatever the
     efficiency.
   - The useful heat carries the efficiency uncertainty (10 190 kWh, about 5 %). Use the
     meter band for the normalised consumption and the useful-heat band for the demand.
5. **Uncertainty budget.** One line per source, and whether it is in the band. The weather
   approximation, the model form and the partial months are listed with their size where
   known, never added. For a dynamic engine the card says the band is a lower bound and gives
   the consistency shift as the size of the model-form effect.
6. **Checks and holdout.** Warnings (none stops the run), the holdout outcome and whether the
   frozen run reproduces the estimate.

## What the example shows

- The calibrated simulation normalises the consumption to the reference year within 0.01 % of
  the truth. Its 95 % band (±1 %) contains the truth.
- The 5P regression, fitted on the same two years, is 1.4 % low on the reference year. The
  difference comes from its form (no solar term, one temperature per month), not from noise.
  It shows why the two normalisations should be compared. The comparison needs the inverse
  model's uncertainty: give it as `reference_check.annual_sd_kWh` when it is known (for
  example from a Guideline 14 uncertainty estimate). Otherwise the flag only says that the
  difference exceeds the bridge band.
- The meter efficiency barely moves the normalised consumption and moves the demand by about
  5 %. A demand figure needs an efficiency measurement or a prior (`heating_generation_scale`).
