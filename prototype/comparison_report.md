# DT-Prototype: five-building comparison

Run date: 2026-09-17. All values below come from fresh executions of the supplied
code and current bundled cases. Energy is **useful sensible demand**, positive
magnitudes, in **MWh/year** unless stated otherwise. Heating and cooling each
include zone demand plus separate sensible AHU demand, except the explicitly
labelled legacy Model 3 comparison. No calibration was performed and no measured
building data were used. These results support comparison and software
verification, not empirical validation or a ranking of physical accuracy.

## 1. Main findings

- Heating agreement is appreciably better than cooling agreement. Relative to
  monthly QSS, ideal dynamic 5R1C heating is -6.8% to +3.1%, and 7R2C heating is
  -0.6% to +5.6%. Dynamic cooling is systematically lower: 5R1C -7.2% to -19.4%,
  and 7R2C -9.7% to -23.4%. These differences are material for cooling decisions.
- The seasonal/AHU simplified model follows monthly QSS more closely when each
  zone is calculated before aggregation. Collapsing zones changes the outcome;
  it is an additional approximation, not an alternative way of summing results.
- Standalone monthly and dynamic-QSS compatibility routes use the same retained
  monthly solver. Agreement verifies routing, not independent physics or empirical validation.
- Basic and extended AHU options give identical sensible results on these
  particular examples. This dataset does not exercise every distinction between
  the two algorithms.
- The reissued workbook recalculates and matches fresh seasonal/AHU Python
  outputs across all 156 case-month rows to less than 1e-7 kWh. The older root
  Markdown table is also reproduced, but represents the **legacy** mode.

## 2. Execution and comparability

All engines now consume one shared GeoJSON, EPW, envelope and schedule dataset.
Test building 1, Test building 2, Test building 3 and Test building 4 have independent lower/upper zones; Test building 5 has
one zone. The weather has 8,760 hourly records on the package's synthetic 2023
calendar. Test building 5 uses 36 m total height and 12 floors. Historical figures using 3 m total height have a different geometry boundary.

The primary dynamic variants use `plants=False`, `latent=False`, hourly steps,
extended AHU, received seasons (heating days 288–120, cooling 152–273), and the
received initial 15 degC state. QSS retains its corresponding defaults. Dynamic
W are integrated as W × timestep hours / 1000. Cooling negatives become positive
magnitudes; zone and AHU heating/cooling are bucketed per zone before summation.
This prevents simultaneous loads in different zones cancelling each other.

The Model 3 seasonal/AHU calculation uses reference-derived monthly gains and UA,
annual-mean airflow, active setpoints, a nearest mass class and monthly AHU
conditions. It has independent balance equations but does not independently
rebuild raw geometry, schedules or solar gains. Two variants are retained:
`Monthly_SS_simplified collapsed` solves one equivalent building; `Monthly_SS_simplified zone sum`
sums the independent lower/upper results (Test building 5 is unchanged).

The collapsed label applies to the four two-zone buildings. **Test building 5 is a native
single-zone case:** its value in that comparison column is an ordinary simplified
single-zone calculation, with no collapse. It needs no second zone, dummy inputs
or zero-area zone. The numeric tables explicitly distinguish `native_single_zone`,
`single_zone_collapsed_from_two_zones`, `individual_zone` and
`sum_of_independent_zones` in the `representation` column.

The simplified Model 3 engine itself solves one zone per input case. The
integration workflow supports two-zone buildings by running that engine for
each zone and summing the outputs. Its collapsed alternative combines both
zones' inputs before the single-zone solve. Simply omitting a second zone from
an originally two-zone building would not perform this collapse: the mapping
must preserve the whole building's areas, heat-transfer boundary and gains.

## 3. Annual heating

| Building | Dynamic_RC 5R1C | Dynamic_RC 7R2C | Monthly_SS | Monthly_SS_simplified collapsed | Monthly_SS_simplified zone sum |
| --- | --- | --- | --- | --- | --- |
| Test building 1 | 304.40 | 318.32 | 320.08 | 296.79 | 315.68 |
| Test building 2 | 128.68 | 138.92 | 138.05 | 128.19 | 137.66 |
| Test building 3 | 300.03 | 314.57 | 304.31 | 290.53 | 301.33 |
| Test building 4 | 1,181.83 | 1,224.84 | 1,159.57 | 1,145.20 | 1,150.35 |
| Test building 5 | 3,022.51 | 3,093.02 | 2,931.19 | 2,908.48 | 2,908.48 |

Candidate minus monthly QSS, percent of monthly QSS:

| building | Dynamic_RC 5R1C | Dynamic_RC 7R2C | Monthly_SS | Monthly_SS_simplified collapsed | Monthly_SS_simplified zone sum |
| --- | --- | --- | --- | --- | --- |
| Test building 1 | -4.90 | -0.55 | 0.00 | -7.28 | -1.37 |
| Test building 2 | -6.79 | 0.63 | 0.00 | -7.14 | -0.29 |
| Test building 3 | -1.41 | 3.37 | 0.00 | -4.53 | -0.98 |
| Test building 4 | 1.92 | 5.63 | 0.00 | -1.24 | -0.80 |
| Test building 5 | 3.12 | 5.52 | 0.00 | -0.77 | -0.77 |

## 4. Annual cooling

| Building | Dynamic_RC 5R1C | Dynamic_RC 7R2C | Monthly_SS | Monthly_SS_simplified collapsed | Monthly_SS_simplified zone sum |
| --- | --- | --- | --- | --- | --- |
| Test building 1 | 63.80 | 62.88 | 72.10 | 66.93 | 69.20 |
| Test building 2 | 30.34 | 29.81 | 34.29 | 32.42 | 34.27 |
| Test building 3 | 35.15 | 34.18 | 37.86 | 35.71 | 37.47 |
| Test building 4 | 72.80 | 68.98 | 84.64 | 79.26 | 79.06 |
| Test building 5 | 216.78 | 206.17 | 269.09 | 254.32 | 254.32 |

Candidate minus monthly QSS, percent of monthly QSS:

| building | Dynamic_RC 5R1C | Dynamic_RC 7R2C | Monthly_SS | Monthly_SS_simplified collapsed | Monthly_SS_simplified zone sum |
| --- | --- | --- | --- | --- | --- |
| Test building 1 | -11.52 | -12.79 | 0.00 | -7.17 | -4.03 |
| Test building 2 | -11.51 | -13.07 | 0.00 | -5.45 | -0.06 |
| Test building 3 | -7.16 | -9.73 | 0.00 | -5.68 | -1.03 |
| Test building 4 | -13.99 | -18.50 | 0.00 | -6.36 | -6.58 |
| Test building 5 | -19.44 | -23.38 | 0.00 | -5.49 | -5.49 |

![Annual model differences — optional archive](docs/validation_archive.md)

The percentage denominator is QSS throughout these tables. A positive value
means the candidate predicts more. These are model differences, not metered
residuals, calibrated-model errors, or evidence that QSS is correct.

Portfolio totals (sum of five actual buildings, without double-counting zones):

| Model | Heating MWh | Cooling MWh |
| --- | --- | --- |
| Dynamic_RC 5R1C | 4,937.45 | 418.87 |
| Dynamic_RC 7R2C | 5,089.67 | 402.01 |
| Monthly_SS | 4,853.21 | 497.98 |
| Monthly_SS_simplified collapsed | 4,769.19 | 468.64 |
| Monthly_SS_simplified zone sum | 4,813.50 | 474.32 |

Test building 5 dominates portfolio heating; the portfolio can conceal building-specific
disagreement. Review all five buildings and zone rows before selecting a method.

## 5. Zone versus AHU contribution

The following separates each total into its two useful-demand components.

| building | variant | zone_heating_MWh | ahu_heating_MWh | heating_MWh | zone_cooling_MWh | ahu_cooling_MWh | cooling_MWh |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Test building 1 | Dynamic_RC 5R1C | 148.73 | 155.67 | 304.40 | 42.94 | 20.86 | 63.80 |
| Test building 1 | Dynamic_RC 7R2C | 161.49 | 156.83 | 318.32 | 42.10 | 20.78 | 62.88 |
| Test building 1 | Monthly_SS | 161.65 | 158.43 | 320.08 | 51.81 | 20.29 | 72.10 |
| Test building 2 | Dynamic_RC 5R1C | 98.57 | 30.11 | 128.68 | 25.01 | 5.33 | 30.34 |
| Test building 2 | Dynamic_RC 7R2C | 108.15 | 30.77 | 138.92 | 24.64 | 5.16 | 29.81 |
| Test building 2 | Monthly_SS | 106.08 | 31.97 | 138.05 | 29.80 | 4.49 | 34.29 |
| Test building 3 | Dynamic_RC 5R1C | 260.90 | 39.13 | 300.03 | 28.66 | 6.49 | 35.15 |
| Test building 3 | Dynamic_RC 7R2C | 274.90 | 39.67 | 314.57 | 27.83 | 6.35 | 34.18 |
| Test building 3 | Monthly_SS | 263.76 | 40.56 | 304.31 | 32.16 | 5.70 | 37.86 |
| Test building 4 | Dynamic_RC 5R1C | 738.31 | 443.52 | 1,181.83 | 32.68 | 40.12 | 72.80 |
| Test building 4 | Dynamic_RC 7R2C | 781.83 | 443.01 | 1,224.84 | 27.99 | 40.98 | 68.98 |
| Test building 4 | Monthly_SS | 734.09 | 425.49 | 1,159.57 | 35.26 | 49.38 | 84.64 |
| Test building 5 | Dynamic_RC 5R1C | 1,380.90 | 1,641.61 | 3,022.51 | 70.28 | 146.50 | 216.78 |
| Test building 5 | Dynamic_RC 7R2C | 1,452.66 | 1,640.36 | 3,093.02 | 57.24 | 148.92 | 206.17 |
| Test building 5 | Monthly_SS | 1,350.61 | 1,580.58 | 2,931.19 | 85.65 | 183.44 | 269.09 |

Monthly profiles expose differences which an annual total can conceal. Numeric
monthly differences, RMSE, MAE, largest differing month and annual bias against
QSS are saved in `monthly_discrepancy_metrics.csv`. These statistics measure
cross-model discrepancy, not validation accuracy.

![Monthly demand profiles — optional archive](docs/validation_archive.md)

## 6. Zone-level results

Individual-zone totals, MWh/year:

| building | zone_id | heating Dynamic_RC 5R1C | heating Dynamic_RC 7R2C | heating Monthly_SS_simplified collapsed | heating Monthly_SS | cooling Dynamic_RC 5R1C | cooling Dynamic_RC 7R2C | cooling Monthly_SS_simplified collapsed | cooling Monthly_SS |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Test building 1 | lower | 101.63 | 110.15 | 119.67 | 122.53 | 46.12 | 46.21 | 49.20 | 51.13 |
| Test building 1 | upper | 202.77 | 208.17 | 196.02 | 197.55 | 17.68 | 16.67 | 20.00 | 20.98 |
| Test building 2 | lower | 48.69 | 55.00 | 57.94 | 58.27 | 21.07 | 20.76 | 23.56 | 24.01 |
| Test building 2 | upper | 79.98 | 83.92 | 79.72 | 79.78 | 9.28 | 9.05 | 10.71 | 10.28 |
| Test building 3 | lower | 66.98 | 73.43 | 75.66 | 76.74 | 24.28 | 24.17 | 27.19 | 28.02 |
| Test building 3 | upper | 233.05 | 241.14 | 225.67 | 227.57 | 10.87 | 10.01 | 10.29 | 9.85 |
| Test building 4 | lower | 287.71 | 310.73 | 295.09 | 296.72 | 5.37 | 4.95 | 2.36 | 2.66 |
| Test building 4 | upper | 894.12 | 914.12 | 855.26 | 862.85 | 67.43 | 64.02 | 76.71 | 81.98 |

For the simplified model, summing zones is the appropriate comparison with the
received dynamic/QSS aggregation convention. The collapsed case remains useful
as an explicitly different screening scenario. Nonlinear utilisation factors,
different schedules, mass-class mapping and area-weighted setpoints mean the
collapsed result need not equal the independent-zone sum.

## 7. Dynamic modelling options and systems

The complete executions include both RC networks, basic/extended AHU, ideal
sensible loads, latent+plant runs, and design-day/static plant sizing. Additional
diagnostic runs toggle latent and plants separately. All hourly files and exact
configurations are retained.

Plant-enabled sensible totals (latent energy is excluded from these columns):

| Building | Option | Heating MWh | Cooling MWh |
| --- | --- | --- | --- |
| Test building 1 | 5R1C_plants_latent_design_day | 305.05 | 60.18 |
| Test building 1 | 5R1C_plants_latent_static | 305.05 | 60.18 |
| Test building 1 | 7R2C_plants_latent_design_day | 319.63 | 58.19 |
| Test building 1 | 7R2C_plants_latent_static | 319.63 | 58.19 |
| Test building 2 | 5R1C_plants_latent_design_day | 128.57 | 28.26 |
| Test building 2 | 5R1C_plants_latent_static | 128.57 | 28.26 |
| Test building 2 | 7R2C_plants_latent_design_day | 138.80 | 27.19 |
| Test building 2 | 7R2C_plants_latent_static | 138.80 | 27.19 |
| Test building 3 | 5R1C_plants_latent_design_day | 290.33 | 32.73 |
| Test building 3 | 5R1C_plants_latent_static | 290.33 | 32.73 |
| Test building 3 | 7R2C_plants_latent_design_day | 298.45 | 30.99 |
| Test building 3 | 7R2C_plants_latent_static | 298.45 | 30.99 |
| Test building 4 | 5R1C_plants_latent_design_day | 1,207.59 | 71.16 |
| Test building 4 | 5R1C_plants_latent_static | 1,207.59 | 71.16 |
| Test building 4 | 7R2C_plants_latent_design_day | 1,270.61 | 66.85 |
| Test building 4 | 7R2C_plants_latent_static | 1,270.61 | 66.85 |
| Test building 5 | 5R1C_plants_latent_design_day | 3,022.41 | 214.03 |
| Test building 5 | 5R1C_plants_latent_static | 3,022.41 | 214.03 |
| Test building 5 | 7R2C_plants_latent_design_day | 3,092.87 | 202.38 |
| Test building 5 | 7R2C_plants_latent_static | 3,092.87 | 202.38 |

The diagnostic runs show that enabling latent alone leaves sensible demand
unchanged for these inputs, whether plants are enabled or disabled. In contrast,
enabling plants changes the radiative/convective emission split used in the RC
solver. Consequently it can change useful sensible demand as well as carrier
consumption. For example, Test building 4 7R2C heating changes from 1,224.84 MWh
in ideal mode to 1,270.61 MWh with the configured system; Test building 3 moves in the opposite
direction, from 314.57 to 298.45 MWh. This is evidenced by isolated toggles and
`runner.py` passing system `sigma()` values into each zone solver.

Static versus design-day sizing does not change sensible demand in these
unlimited-load runs; sizing affects plant conversion/capacity parameters.
For Test building 5, design-day versus static sizing changes annual gas from 3,918.66 to
4,161.88 MWh in 5R1C (+6.2%) and from 4,009.75 to 4,211.86 MWh in 7R2C (+5.0%).
This deserves a separate systems review even though the sensible totals match.
`dynamic_carriers_and_other_enduses.csv` contains the actual gas, plant electricity,
appliances, DHW and renewable quantities. These are different boundaries and
must not be added indiscriminately or compared to useful heating/cooling.
The current runner does not expose a clean end-use-by-carrier allocation, so
whole-plant electricity is not labelled as cooling electricity here.

Natural ventilation, DHW storage and solar technologies are retained where
configured. No artificial capacity limits, altered schedules, sub-hourly
convergence sweep, warm-up cycle, weather perturbation, calibration or scenario
parameter sweep was introduced. Those are additional studies, not implicit
variants of this benchmark.

## 8. Legacy table and spreadsheet verification

The original `annual_side_by_side_outputs.md` is reproduced across 13 cases and
both energy terms (maximum difference from its rounded numbers:
0.04938 kWh). Its aggregate tables are:

Heating MWh, then cooling MWh:

| Building | Monthly_SS | Model 3 legacy |
| --- | --- | --- |
| Test building 1 | 320.08 | 277.87 |
| Test building 2 | 138.05 | 127.21 |
| Test building 3 | 304.31 | 299.44 |
| Test building 4 | 1,159.57 | 1,153.61 |
| Test building 5 | 2,931.19 | 2,850.49 |

| Building | Monthly_SS | Model 3 legacy |
| --- | --- | --- |
| Test building 1 | 72.10 | 77.55 |
| Test building 2 | 34.29 | 41.96 |
| Test building 3 | 37.86 | 36.33 |
| Test building 4 | 84.64 | 58.02 |
| Test building 5 | 269.09 | 194.94 |

Legacy Model 3 has no separate AHU term, does not apply the newer seasonal/AHU
boundary, and retains its historical cooling ratio equation. Therefore these
rows are `NOT_COMPARABLE` for strict total-boundary verification; they remain
visible for continuity with the user's example. Large legacy deviations are
not evidence against the seasonal/AHU workbook.

The actual workbook is the newer seasonal/AHU implementation. A read-only
in-memory recalculation with artifact-tool was compared to newly executed Python
using building/zone/period keys. Maximum monthly heating difference is
5.82e-11 kWh; cooling is
1.46e-11 kWh. This verifies the
translation for supplied inputs. It is not a recalculation in Microsoft Excel,
an independent weather model, or empirical validation. The reissued workbook changes labels only; its formulas and numeric inputs are preserved.

## 9. Problems and development gaps

| Priority | Finding and evidence | Consequence and next action |
|---|---|---|
| High | Cooling differs materially across detail levels, especially Test building 5 and Test building 4. See annual, monthly and component tables. | Preserve hourly/zone/AHU diagnostics; compare return-air assumptions, time-varying gains and controls, utilisation factors and mass. Do not tune tolerances or claim accuracy from inter-model closeness. |
| Resolved | Aggregate rows previously obscured zone representation. | Explicit representation and variant columns distinguish native single zone, collapsed and zone sum. |
| High | `plants=True` changes emitter splits and hence useful demand, not only energy conversion. | Decouple emitter physics from carrier conversion in a future adapter. Expose emitter assumptions in configuration and result manifests. Preserve existing behaviour with tests before refactoring. |
| High | AHU heat remains nonzero outside the zone heating season. Both dynamic and QSS compute AHU conditioning whenever scheduled airflow is present; season selects supply mode rather than turning the AHU off. | Confirm intended operating semantics with the building operator. Introduce explicit AHU availability if needed; do not silently zero current totals. |
| High | No measured data for these five buildings, no untouched validation period, and missing original external benchmark artifacts. | Recover meter boundaries, quality flags and observations; distinguish regression protection, independent reference validation and empirical validation. |
| High | Legacy `model3.py:636` calibrates on every metered row; the newer integration 5P fitter explicitly separates calibration/validation flags. | Keep legacy calibration only as a compatibility baseline. Route future real-meter calibration through the integration fitter and its leakage tests. No measured fit was used for the five-building results here. |
| Medium | Dynamic output exposes signed net AHU sensible load but omits the separate heating/cooling coil loads used internally for plants. | Export per-zone coil heat/cool and latent terms to avoid loss of reheat/dehumidification information on other AHU settings. Current sensible comparison is restricted to the supplied non-humidity-controlled cases. |
| Medium | A long-path integration run fails while writing the 5P SVG; the same suite passes with shorter paths. | Shorten/hash output filenames, preserve full identifiers in manifests, and add a Windows long-path regression case. This is an I/O portability defect, not a demonstrated physics failure. |
| Resolved | Duplicate monthly packages and input copies were consolidated. | Shared inputs and one monthly solver; dynamic and Model 3 balances remain independent. See the refactor verification report. |
| Medium | EPW reader assumes 8,760 records and a synthetic non-leap calendar; validation evidence is limited for leap years, missing/sentinel values and all solar paths. | Make calendar/hour convention explicit and add independent raw-record, missing-data and solar reference checks. |
| Medium | QSS ground is a 0.7-U outdoor-temperature approximation; mass, airflow and gains are further simplified in Model 3. | Record method IDs and mappings; test alternatives as declared scenarios rather than changing baseline assumptions. |
| Medium | Dynamic initial state is 15 degC with no explicit warm-up here. In two-zone runs configured capacity limits are passed to each zone solver. | Test initial-state sensitivity and clarify whether capacity limits mean per-zone or shared building plant. Do not interpret unlimited-load runs as evidence of capacity adequacy. |
| Medium | Exact upstream commits, full standard edition/clause mapping, Model 3 licence and standalone licence text are incomplete. README versions and historical links are stale. | Recover provenance and licence chain; fix documentation before distribution/compliance claims. |
| Open | The common CLI isolates per-building failures and writes status manifests; 10/100/1,000-building performance and resumability remain unverified. | Benchmark and add resumability before portfolio production. |

AHU heating during May–September (zone heating unavailable), kWh:

| building | ahu_heating_kWh |
| --- | --- |
| Test building 1 | 9,356.17 |
| Test building 2 | 1,865.74 |
| Test building 3 | 2,366.66 |
| Test building 4 | 25,413.45 |
| Test building 5 | 94,404.29 |

This is an observed shared operating assumption. It is not independently
established as a bug. Similarly, the detailed causes of every dynamic/QSS cooling
gap have not been isolated by controlled physics ablations; the report names
the relevant differences without claiming a complete causal attribution.
Current architecture, retained gaps and migration evidence are documented under `docs/`.

## 10. Verification status

| Check | Result |
|---|---|
| Dynamic retained suite | 139 passed; unavailable external-fixture test archived |
| Standalone QSS original suite | 1 passed (all five annual cases) |
| Integration retained suite | 23 passed; duplicate monthly regression removed |
| Pre-refactor long-path diagnostic | 23 passed, 1 file-path failure in 5P reporting; use short output paths |
| Final consolidated suite | 169 passed |
| Independent launchers | Six configurations passed against the numerical benchmark |
| Legacy standalone smoke | PASS |
| Model 3 immutable reference CSVs | Byte-for-byte reproduction passes in integration suite |
| Core input consistency | One shared input dataset and manifest |
| Refactor numerical regression | See refactor verification report; original evidence is archived |
| Dynamic QSS versus standalone QSS monthly maximum | 0 kWh |
| Workbook versus fresh seasonal/AHU Python | 156 rows, heating/cooling below 1e-7 kWh |
| Comparison data | Unique keys, 12 months per case, finite nonnegative loads, zone+AHU identities |

Earlier preliminary executions and their failures are retained in the archive.
The current consolidated suite passed all 169 tests. All six independent
launcher configurations reproduce the benchmark within 3e-11 kWh. The full
before/after numerical comparison covers 19,642,320 values and is recorded in
`docs/refactor_verification.md`. Short output paths remain appropriate for
the retained 5P reporting implementation.

## 11. Next step toward one Digital Twin

1. Maintain the frozen input/result regression evidence. Recover missing
   licences, upstream versions and original benchmark artifacts.
2. Extend the shared input contract in `docs/data_contracts.md` while preserving
   the now-independent dynamic, monthly and simplified launchers. Improve
   schema coverage and explicit emitter/AHU/energy-boundary configuration.
3. Resolve AHU operating seasons and production zone topology using actual
   building operating information. First investigate cooling and component
   differences on Test building 5 and Test building 4; keep Test building 1/Test building 2/Test building 3 zone cases.
4. Build a transparent system/carrier layer with end-use allocations, then
   connect quality-controlled meters. Fit only declared calibration periods;
   assess untouched validation observations and use 5P as a diagnostic bridge.
5. Add input validation, per-building failures, resumability and portfolio
   benchmarks before a polished unified notebook/UI workflow.

The present comparison does not justify choosing an engine solely because it
matches another. The selection should follow intended decision, required time
resolution, available inputs and independent validation evidence.

## 12. Files and reproduction

Primary execution: `20260917_dt_prototype_verification_001`. Additional toggle diagnostics:
`20260917_dt_prototype_diagnostics_001`. This report directory contains annual/monthly numeric
tables, component differences, historical and workbook reconciliation, source
hashes and saved figures. The raw execution contains every hourly dynamic
series, configuration, mapped Model 3 input, weather artifact and test log.

From the project root, use the prepared `.venv-comparison` interpreter:

```powershell
.\.venv-comparison\Scripts\python.exe scripts/compare_tools.py --run-id NEW_UNIQUE_RUN_ID
.\.venv-comparison\Scripts\python.exe scripts/compare_tools.py --worker dynamic --diagnostic --output outputs/NEW_DIAGNOSTIC_ID
# The runner uses a short, unique basetemp beneath outputs for Windows.
# Recalculate workbook read-only using the bundled Node runtime:
node scripts/check_workbook.mjs outputs/NEW_UNIQUE_RUN_ID
.\.venv-comparison\Scripts\python.exe scripts/build_comparison_report.py --source outputs/NEW_UNIQUE_RUN_ID --diagnostic outputs/NEW_DIAGNOSTIC_ID --output outputs/NEW_REPORT_ID
```

Always use a new run/report ID. The exact commands, versions, source and result
hashes accompany the artifacts. The prepared environment inherits the bundled
Python's NumPy/pandas; the manifest records this rather than claiming a fully
isolated or universally pinned installation.
