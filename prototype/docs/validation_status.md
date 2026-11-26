# Current capability and validation status

Latest addition: **20 November 2026, TOWT and daily change point replaced by OpenDSM in the method registry** (first
section below; the test suite was not run). Before it, the same day: **asset names without
"insulation"** and the **wording of the cross-check note on the calibration card**.
Before them, on 19 November 2026: **decisions D1–D5 of the bridge
verification**, **bridge verification on the five documented buildings (session 6,
synthetic)**, **reference-year band and
calibration card (session 5)**, **consistency step and coefficient bridge (session 4)** and
**bridge calibration with priors (session 3)**.
Before them, on 18 November 2026:
- **scale overrides (WP-C2)**: seven study overrides and their use in the bridge
  calibration;
- **bridge calibration (sessions B1 + B2)**: the new `dt-calibrate --method bridge`. Before it: **16 November 2026,
amendments of release 0.7.0 before the upload**
(first section below; test selection without skips, method registry, basis of inverse
KPIs, release documents; no calculation changed). Before it: **15 November 2026, WP17b
5R1C heat-capacity correction, final state of
release 0.7.0** (main suite, full BESTEST matrix, isolated OpenDSM
backend and the v0.7.0 workbook edition; [release notes](release_0_7_0.md)). Same day:
release 0.7.0 (WP15, before the correction),
WP17a 5R1C heat capacity check and sensitivity, WP14 project workbook, WP16 convective fraction of the ideal load,
WP13 overheating and thermal autonomy, WP12 calibration,
WP10 measured-year weather and performance gap,
WP9 recipe runner,
WP8 M&V KPIs, WP7 OpenDSM daily backend, WP6 method registry, WP5
comfort KPIs, WP4 KPI input workbook, WP3 KPI sources, WP2 KPI core, WP1 building
facts export and WP0 baseline for the v0.7.0 work packages.
Before them: 14 November 2026, ASHRAE
140-2007 BESTEST comparison of Dynamic_RC. Latest capture of both
environments: **12 November 2026, version 0.6.0 physics
corrections, complete main suite and isolated OpenDSM backend**. The
earlier same-day sections record the v0.5.1 implementation and its independent
[engineering review](review_20261112.md). Dated reports
retain their original source state and counts; software regression checks are
not new scientific or measured-building validation.

## TOWT and daily change point replaced by OpenDSM — 20 November 2026

Evidence: [reports/towt_opendsm_20261120](../reports/towt_opendsm_20261120/README.md).
Version unchanged (0.7.0). Registry status and notes only; no calculation changed. `towt` is
`superseded` by `opendsm_hourly` and `opendsm_daily`, `cp_daily` by `opendsm_daily`; no method is
`planned` any more. E7, E8 and E10 notes point to OpenDSM.

| Check | Outcome | Scope |
|---|---|---|
| Test suite | **Not run**, at the owner's request; `tests/test_method_registry.py` updated to the new expectations | — |
| Registry import and self-check | Passed; inverse backends unchanged (`5p_monthly`, `opendsm_billing`, `opendsm_daily`, `opendsm_hourly`) | `common/solvers.py` |
| `docs/method_registry.md` | Regenerated; equal to `registry_markdown()` | Generated page |
| Selecting `towt` or `cp_daily` | Refused, naming the replacements (`opendsm_hourly` or `opendsm_daily`; `opendsm_daily`) | `model_settings` |
| KPI catalogue | Loads (107 rows); `check_kpi_catalogue.py` against the synoptic workbook: no differences | `configs/kpi_catalogue.csv` |

## Asset names without "insulation" — 20 November 2026

Evidence: [reports/asset_names_20261120](../reports/asset_names_20261120/README.md).
Version unchanged (0.7.0). The envelope assets are renamed `facade`, `roof`, `basement`
(categories `envelope.wall|roof|ground`); no calculation changed.

| Check | Outcome | Scope |
|---|---|---|
| Asset outputs, before against after | **37 of 37 files identical** once the old names are mapped to the new ones (quantities, characterisation, LCA, LCC, `verify_assessments.py`) | `compare_asset_outputs.json` |
| CI selection, no weather file | **1337 passed + 3 subtests, 0 skipped** (same as before); one test renamed by its parameter; accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1351 passed + 3 subtests, 0 skipped** (same as before); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical**; signature and sampled methods identical | `compare_energy_all.json`, `compare_existing_methods.json` |

## Calibration card, cross-check note — 20 November 2026

Evidence: [reports/bridge_card_wording_20261119](../reports/bridge_card_wording_20261119/README.md).
Version unchanged (0.7.0). Wording of `calibration_card.md` only; no calculation changed.

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1337 passed + 3 subtests, 0 skipped** (before: 1336 + 3); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1351 passed + 3 subtests, 0 skipped** (before: 1350 + 3); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical**; signature and sampled methods identical | `compare_energy_all.json`, `compare_existing_methods.json` |

## Decisions D1–D5 of the bridge verification — 19 November 2026

Evidence: [reports/bridge_d1_d5_20261119](../reports/bridge_d1_d5_20261119/README.md) and the
verification rerun [after_d1_d5](../reports/bridge_verification_20261119/after_d1_d5/README.md).
Version unchanged (0.7.0).
- **D1:** robust (HC3) covariance by default for OLS.
- **D2:** holdout against the prediction band.
- **D3:** misfit check on the excluded months.
- **D4:** `at_bound` and the consistency warnings.
- **D5:** DHW refusal with a hint.

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1336 passed + 3 subtests, 0 skipped** (before: 1326 + 3); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1350 passed + 3 subtests, 0 skipped** (before: 1340 + 3); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical**; signature and sampled methods identical | `compare_energy_all.json`, `compare_existing_methods.json` |
| Verification rerun (synthetic) | Estimates identical. Joint coverage 0.88 → 0.91 (building 1: 0.65 → 0.75). Holdout band 92 % consistent (Guideline 14: 62 %). No D3 flag with correct inputs. Wrong fixed AHU flow flagged 10 of 16. B4 at the bound flagged 10 of 10 | `after_d1_d5/acceptance.json` |

## Bridge verification on the five documented buildings (session 6) — 19 November 2026

Evidence: [reports/bridge_verification_20261119](../reports/bridge_verification_20261119/README.md)
(summary tables in `summary.md`). Version unchanged (0.7.0); no source file changed.

**This is synthetic verification, not empirical validation.** The truths are forward runs
with known parameters on the five buildings of `comparison_report.md`, regenerated at 0.7.0.
The measured years are seeded perturbations of the example EPW. No measured building data are
involved. Scope: 209 calibrations plus 100 diagnostic ones,
`scripts/verify_bridge_five_buildings.py`.

| Scenario | Outcome |
|---|---|
| V1 identity, noise-free | **Pass on all five** (bias ≤ 3e-6), including the AHU-dominated buildings |
| V1 identity, 3 % noise × 20 seeds | Joint 95 % coverage **0.88** (expected 0.88–1.0); building 1: 0.65 with OLS, 0.95 with `wls_relative` (diagnostic). Holdout accepted 62 %; a perfect model would be accepted in 74 % of the same noisy holdouts |
| V2 documented inputs as the truth | Training within Guideline 14 on all five; holdout rejected on 2 (structure mismatch); truth inside the reference-year band on 4 of 5 |
| V3a Monthly_SS against dynamic truths | Reference-year error below the documented engine spread on 7 of 10. Not on buildings 20 and 21 (5R1C), where the engine difference sits in the AHU coil that the two parameters do not act on |
| V3b Dynamic_RC with the consistency step | **Pass on all five** (≤ 0.0034 ach, ≤ 0.023 K) |
| V3c 5R1C engine against a 7R2C truth | Model-form bias +0.08 to +0.39 ach; reference-year error ≤ 0.4 % |
| V4 data situations | One year: wider intervals, noisy s². Monthly-mean year: flagged; bias within X-8 on 4 of 5 (building 18: 0.045 ach, −0.20 K). Meter efficiency: as expected |
| V5 AHU | Flow recovered exactly (Monthly_SS truth). AHU fixed and wrong: infiltration +10 to +19 %, retrofit saving −22 to −24 %, **not flagged**. Dynamic truth, flow free: **false convergence of B4 at the flow bound** on 2 buildings; with a flow prior, correct on all four |

Six findings and the open decisions D1–D5 are in the evidence README. No tolerance was
widened and no code was changed.

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1326 passed + 3 subtests, 0 skipped** (unchanged); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1340 passed + 3 subtests, 0 skipped** (unchanged); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical**; signature and sampled methods identical | `compare_energy_all.json`, `compare_existing_methods.json` |

## Reference-year band and calibration card (session 5, B6 + B7) — 19 November 2026

Evidence: [reports/bridge_b6_b7_20261119](../reports/bridge_b6_b7_20261119/README.md). Version
unchanged (0.7.0).
- B6: the calibrated result on the reference year with statistical, meter-efficiency and
  combined bands, and the cross-check with the inverse normalisation. For Dynamic_RC the
  outputs state that the band is a lower bound (model form not included) and give its size.
- B7: a calibration card for every bridge run. Recipe paths for the bridge fields.
- Worked example: [bridge_calibration_example.md](bridge_calibration_example.md).

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1326 passed + 3 subtests, 0 skipped** (before: 1313 + 3); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1340 passed + 3 subtests, 0 skipped** (before: 1327 + 3); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted (OpenDSM rerun with an absolute interpreter path, see the evidence) | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical**; signature and sampled methods identical | `compare_energy_all.json`, `compare_existing_methods.json` |
| Band | Contains the truth; equals the frozen run; coverage 0.93–0.97 on a linear model | `tests/test_calibration_bridge.py` |
| Meter efficiency | Useful-heat term 43–82 times the meter term on the fixtures | `tests/test_calibration_bridge.py` |
| Cross-check; card; recipe | Consistent and inconsistent cases; card numbers equal their source files; relative paths resolved | `tests/test_calibration_bridge.py` |
| Worked example (synthetic) | Reference-year gas within 0.01 % of the truth; the 5P normalisation is 1.4 % low and is flagged | `worked_example_summary.json` |

## Consistency step and coefficient bridge (session 4, B4 + B5) — 19 November 2026

Evidence: [reports/bridge_b4_b5_20261119](../reports/bridge_b4_b5_20261119/README.md). Version
unchanged (0.7.0).
- B4: indirect inference with the bridge as the auxiliary model, for Dynamic_RC and
  Monthly_SS_simplified (binding matrix, covariance B⁻¹ C B⁻ᵀ, `model_form.csv`).
- B5: calibration from the coefficients of a `dt-inverse-models` 5p_monthly artifact.

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1313 passed + 3 subtests, 0 skipped** (before: 1304 + 3); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1327 passed + 3 subtests, 0 skipped** (before: 1318 + 3); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical** | `compare_energy_all.json` |
| B4 on Dynamic_RC 5R1C | Bridge alone (0.591 ach, 22.81 °C); with the consistency step (0.8008, 20.999) against the truth (0.8, 21.0), 6 engine runs | `tests/test_calibration_bridge.py` |
| B4 identity; model form | Monthly_SS: shift below 1e-6, B ≈ I. Monthly_SS against the 5R1C truth (0.737, 21.38), flagged | `tests/test_calibration_bridge.py` |
| B5 | Exact recovery (0.8000, 21.000) from the analytic start, change-point grids 0.1 and 0.5 °C; OpenDSM artifacts refused | `tests/test_calibration_bridge.py` |

## Bridge calibration with priors (session 3) — 19 November 2026

Evidence: [reports/bridge_b3_20261119](../reports/bridge_b3_20261119/README.md). Version
unchanged (0.7.0).
- Gaussian priors (MAP, posterior, shrinkage, allocation within groups, data-only estimate).
- `dhw_scale` and `heating_generation_scale` in the bridge.

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1304 passed + 3 subtests, 0 skipped** (before: 1294 + 3); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1318 passed + 3 subtests, 0 skipped** (before: 1308 + 3); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical** | `compare_energy_all.json` |
| MAP | Equals the linear-Gaussian closed form (1e-8); weak priors reproduce the data-only estimate | `tests/test_calibration_bridge.py` |
| Allocation | Exact on a collinear model. Approximate in the tool, because the data partly separate infiltration from the U scale (0.70 against 0.62) | `tests/test_calibration_bridge.py` |
| New parameters | Gains 1.3, DHW 1.4 recovered; generation scale with priors replaces Type B | `tests/test_calibration_bridge.py` |

## Scale overrides (WP-C2) — 18 November 2026

Evidence: [reports/wp_c2_20261118](../reports/wp_c2_20261118/README.md). Version unchanged
(0.7.0). The overrides are `opaque_u_scale`, `window_u_scale`, `electric_gains_scale`,
`dhw_scale`, `heating_generation_scale`, `ventilation_flow_scale` and
`ahu_heat_recovery_eff`.

| Check | Outcome | Scope |
|---|---|---|
| CI selection, no weather file | **1294 passed + 3 subtests, 0 skipped** (before: 1235 + 3); accepted | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1308 passed + 3 subtests, 0 skipped** (before: 1249 + 3); accepted | `tests-main.xml` |
| OpenDSM; full BESTEST matrix | **9; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| All engines, before against after | **320 of 320 tables byte-identical** | `compare_energy_all.json` |
| Exactness | s = 1 byte-identical snapshot; U × s to 1e-12 for layered and `u_value` libraries; gains, DHW, AHU coil × s; delivered heating ÷ s; heat-recovery coil formula | `tests/test_scale_overrides.py` (57) |
| Bridge | U scale with the set point, and AHU flow with infiltration and set point, recovered; the conditional information share of the AHU flow is warned | `tests/test_calibration_bridge.py` (+2) |

## Bridge calibration, sessions B1 + B2 — 18 November 2026

Evidence: [reports/bridge_b1_b2_20261118](../reports/bridge_b1_b2_20261118/README.md).
Version unchanged (0.7.0). A new calibration method; no engine, inverse solver, default or
existing result changed. Synthetic verification only: no measured building yet.

| Check | Outcome | Scope |
|---|---|---|
| CI selection `-m "not opendsm and not bestest"`, no weather file | **1235 passed + 3 subtests, 0 skipped** (before: 1196 + 3); accepted by `check_test_evidence.py` | `tests-ci-no-weather.xml` |
| Main suite with the weather file | **1249 passed + 3 subtests, 0 skipped** (before: 1210 + 3); accepted | `tests-main.xml` |
| OpenDSM with the isolated worker; full BESTEST matrix | **9 passed; 1 passed**; accepted | `tests-opendsm.xml`, `tests-bestest-full.xml` |
| New tests | `tests/test_calibration_bridge.py` (39); no existing test changed | |
| All engines, example project, old code against new | **320 of 320 tables byte-identical** | `compare_energy_all.json` |
| Existing calibration methods, old against new | `signature` and `sampled`: identical candidates, holdout, manifest and frozen run (only folder paths differ) | `compare_existing_methods.json` |
| Bridge identity | Bridge paths against Monthly_SS ≤ 2e-15; meter attribution reproduces a perturbed run ≤ 6e-16 | test file |
| Recovery (synthetic truths) | Exact from one, two or four years; monthly-mean temperatures within 0.03 ach / 0.15 K; noisy meter inside the F joint region | test file, `x1_case_template_*` |
| Sub-meters | AHU heat meter (Test building 1) and electricity meter (parametric example) reduce the standard errors | test file |

Limits:
- one building and one main meter, plus its sub-meters;
- monthly rows; heating parameters (infiltration, set point);
- no priors, no dynamic-engine consistency step, no reference-year band yet (sessions 3–5);
- leap years refused.

## Amendments of release 0.7.0 before the upload — 16 November 2026

Evidence: [reports/review_amendments_20261116](../reports/review_amendments_20261116/README.md).
Version unchanged (0.7.0, not yet published). Tests that need the BESTEST weather file are
selected by marker (`bestest`, new `bestest_full`) instead of skipped; the calibration
methods are `implemented` in the registry; inverse and M&V KPI rows take `basis` from the
source type of their series; release documents name only tools in the repository.

| Check | Outcome | Scope |
|---|---|---|
| All engines, example project, before and after | **320 of 320 tables byte-identical** | `compare_energy_all.json` |
| Recipe example, before and after | `kpis.csv` differs only in `basis` of the 30 inverse rows (`measured` → `simulated`); `coverage.csv` identical | `compare_recipe.json` |
| CI selection `-m "not opendsm and not bestest"`, no weather file | **1196 passed, 0 skipped**; accepted by `check_test_evidence.py` (before: 1191 passed, 9 skipped, rejected) | `tests-ci-no-weather.xml` |
| Main suite `-m "not opendsm and not bestest_full"`, with the weather file | **1210 passed, 0 skipped**, 3 subtests passed; accepted (before: 1205 passed, 1 skipped, rejected) | `tests-main.xml` |
| Full BESTEST matrix `-m bestest_full` | **1 passed**; accepted | `tests-bestest-full.xml` |
| OpenDSM tests with the isolated worker | **9 passed**; accepted | `tests-opendsm.xml` |
| New tests | `tests/test_inverse_kpi_basis.py` (5 tests) | |
| Existing tests changed (owner's approval) | Markers and the weather fixture in four BESTEST-dependent files; the planned set in `tests/test_method_registry.py`; no assertion on a number | Evidence §3 |
| Release procedure of [release/CI](release_and_ci.md) | Every command run: KPI recomputation 150 rows, largest relative difference 5.0e-16; assessments passed; Monthly_SS_simplified golden outputs passed | `verify_kpis_example.json`, `verify_assessments.json`, `model3_check.log` |
| Documentation links and script names | Every relative link resolves; no page names a missing script without saying so | `check_links.json` |

## WP17b 5R1C heat-capacity correction (final 0.7.0) — 15 November 2026

Evidence: [reports/wp17b_5r1c_capacity_20261115](../reports/wp17b_5r1c_capacity_20261115/README.md).
Owner's decision after WP17a: C_m without surface resistances (ISO 13790 G.7) and both
faces of slabs inside a zone (ISO 13786 Annex A), in Dynamic_RC 5R1C and Monthly_SS (hence
simplified and VBDD); 7R2C unchanged; no setting for the 0.6.0 method.

| Check | Outcome | Scope |
|---|---|---|
| New capacity tests | One function in both models; room face without films; Annex D Example 1 224 kJ/(m²K); IntFloor floor face plus IntCeiling ceiling face; zone C_m and A_m equal to WP17a option C0nf | `tests/test_5r1c_capacity_iso13790.py` |
| Complete main suite | **1205 passed, 1 skipped** (full BESTEST matrix, run separately), 3 subtests passed | `tests-main.xml` |
| OpenDSM tests with the isolated worker | **9 passed** | `tests-opendsm.xml` |
| Full BESTEST matrix against the regenerated record | **34 passed** | `tests-bestest-full.xml` |
| BESTEST S1, 5R1C, 1 step per hour (all outputs) | 38 within, 6 borderline, **0 outside** (0.6.0: 33 / 5 / 6); high mass 21/1/0, low mass 17/5/0; 7R2C unchanged | `bestest_counts.json`, [BESTEST validation](bestest_validation.md) |
| All engines, example project, against WP0 (0.6.0 code) | 140 of 320 tables byte-identical (all Dynamic_RC 7R2C); 180 changed (5R1C-based solvers); Dynamic_RC 5R1C and Monthly_SS equal to the WP17a option C0nf (relative difference 0.0) | `compare_energy_all_vs_wp0.json`, `example_check_vs_wp17a_C0nf.json` |
| Five example buildings, annual change per building | Heating −0.2 to −5.5 %; cooling Dynamic_RC 5R1C −8.1 to −20.4 %, monthly solvers −6.4 to −50.5 %; VBDD fixed utilisation and 7R2C unchanged | `example_change_summary.csv` |
| Workbook edition v0.7.0 | Generator reproduced both v0.6.0 editions (132,470 cells, 0 mismatches); native Excel 0 formula errors in 339,794 formulas; 83,640 live monthly and 656 annual comparisons, 0 mismatches; all check rows PASS; VBDD reference 27,456 comparisons, 0 mismatches; 188,294 formulas identical | [record](../reports/workbooks/verification_v070_20261115.json) |
| Existing tests changed (owner's approval) | Pinned 0.6.0 values in the five-case regression, two simplified adapter tests and the BESTEST summary count; old values in comments | Evidence §3 |
| Calibration | Signature fit on a 0.1 °C change-point grid (owner's choice); WP12 test recovers 0.800 ach, 20.92 °C | `tests/test_calibration.py` |

## Release 0.7.0 (WP15) — 15 November 2026

Evidence: [reports/wp15_release_20261115](../reports/wp15_release_20261115/README.md).
Recorded before the WP17b capacity correction of the same day; the final state of 0.7.0 is
the section above.

| Check | Outcome | Scope |
|---|---|---|
| All engines, example project, version 0.7.0, against the WP0 baseline | **320 of 320 tables byte-identical** | `compare_energy_all_vs_wp0.json` |
| Complete main suite | **1196 passed, 1 skipped** (the full BESTEST matrix, run separately), 3 subtests passed | `tests-main.xml` |
| OpenDSM tests with the isolated worker | **9 passed** | `tests-opendsm.xml` |
| Full BESTEST matrix (`DT_BESTEST_FULL=1`) | **34 passed**: the recorded matrix reproduces | `tests-bestest-full.xml` |
| KPI coverage | 70 codes: 34 calculated, 29 recorded, 7 future release | `kpi_coverage.csv` |

## WP17a 5R1C heat capacity: check against ISO 13786/13790 and simulated options — 15 November 2026

Report: [reports/wp17a_5r1c_capacity_20261115](../reports/wp17a_5r1c_capacity_20261115/README.md).
Standards: UNI EN ISO 13786:2008, UNI EN ISO 13790:2008. No code under `src/` changed in
WP17a; the owner's decision is implemented in WP17b (section above).

| Check | Outcome | Scope |
|---|---|---|
| ISO 13786 detailed κ against Annex D Examples 1 and 2 | Reproduced within 0.5 kJ/(m²K), with and without surface resistances | `tests/test_iso13786_examples.py` |
| ISO 13790 Eq. (65), (66), 24 h period | As written | Code review |
| Surface resistances in the 5R1C κ | **Deviation**: included; ISO 13790 G.7 leaves them out and the network models them as H_ms | Report §1 |
| Faces of internal slabs | **Deviation**: ceiling face counted twice, floor face never | Report §1 |
| Simulated options, BESTEST S1, 5R1C (high mass, within-borderline-outside) | Present 15-1-6; without surface resistances 21-1-0; Annex A 21-1-0; Table 12 classes and uniform scaling push low-mass cases out | `bestest_summary.csv`; table also in [BESTEST validation](bestest_validation.md) |
| Five example buildings | Without surface resistances: Dynamic_RC 5R1C cooling −9.7 %, Monthly_SS cooling −14.1 %, heating within 2 % | `example_change_vs_C0.csv` |
| Present option against the recorded BESTEST values | Largest difference 5e-8 (record rounding) | Same run |

## WP14 project workbook — 15 November 2026

Evidence: [reports/wp14_project_workbook_20261115](../reports/wp14_project_workbook_20261115/README.md). User page: [project workbook](project_workbook.md).

| Check | Outcome | Scope |
|---|---|---|
| Shipped workbook compiled and run, all engines, against WP0 | **320 of 320 tables byte-identical**; Monthly_SS 40 of 40 | `compare_*_vs_wp0.json` |
| Compiled files against the tabular example | Geometry CSV byte-identical; libraries and energy JSON equal with the same order and number types | `tests/test_project_workbook.py` |
| Rejections | 13 malformed-workbook cases; GeoJSON projects and existing outputs | Same file |
| Complete main suite | **1192 passed, 1 skipped, 3 subtests passed** (1171 + 21 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP16 convective fraction of the Dynamic_RC ideal load — 15 November 2026

Report: [reports/wp16_ideal_load_20261115](../reports/wp16_ideal_load_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Setting absent, all engines against WP0 | **320 of 320 tables byte-identical** | `compare_energy_all_vs_wp0.json` |
| Explicit 0.65 against absent, both networks | Identical | `tests/test_ideal_load_fraction.py` |
| Fraction 1.0, `plants = false`, BESTEST 600 and 900 (S1, both networks) | Within 1e-6 of the recorded template-route values | Same file |
| Rejections | Outside [0, 1], boolean, string, NaN, with `plants = true` | Same file |
| Full BESTEST matrix (`DT_BESTEST_FULL=1`) | **34 passed**: the record reproduces | `tests-bestest-full.log` |
| Complete main suite | **1171 passed, 1 skipped, 3 subtests passed** (1157 + 14 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP13 overheating (R1, TM52) and thermal autonomy (R2) — 15 November 2026

Evidence: [reports/wp13_overheating_20261115](../reports/wp13_overheating_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| TM52 hand cases (constant T_rm, T_max = 28.4 °C) | Each criterion alone, two criteria together, rounding, period and occupancy, T_rm limits | `tests/test_overheating.py` |
| Engine rows | Zone rows equal the function; building = worst zone; R2 = 100 − IEQ2 on the same run | Same file |
| Free-running only | Runs with heating or cooling give `missing_stream` for R1 and R2 | Same file |
| Real free-running run | Parametric example, Dynamic_RC 5R1C, zero loads, all R rows present | Same file |
| Five example buildings, free-running | Three buildings overheat (all three criteria with 5R1C, two with 7R2C); R2 36–56 % | `building_summary.csv` |
| Complete main suite | **1157 passed, 1 skipped, 3 subtests passed** (1147 + 10 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP12 calibration — 15 November 2026

Evidence: [reports/wp12_calibration_20261115](../reports/wp12_calibration_20261115/README.md). User page: [calibration](calibration.md).

| Check | Outcome | Scope |
|---|---|---|
| Synthetic recovery, signature method (truth 0.8 ach, 21 °C) | 0.822 ach, 20.82 °C in 5 runs; training CV(RMSE) 0.61 %; holdout accepted | `calibration_summary.json`, `tests/test_calibration.py` |
| Synthetic recovery, sampled method (seed 2026, 16 runs) | Best 0.760 ach, 20.68 °C, CV(RMSE) 7.95 %; holdout rejected; a different parameter pair ranks second | Same |
| Holdout never used in ranking | Tripled holdout values leave `candidates.csv` identical | `tests/test_calibration.py` |
| Budget, seed, frozen snapshot | Runs never exceed the budget; same seed gives the same table; frozen run reproduces the best run | Same |
| Rejections | 21 configuration cases; a failing run marks the manifest `failed` | Same |
| No behaviour change | Monthly_SS against WP0: 40 of 40 tables byte-identical | `compare_energy_mss_vs_wp0.json` |
| Complete main suite | **1147 passed, 1 skipped, 3 subtests passed** (1117 + 30 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP10 measured-year weather, alignment and performance gap — 15 November 2026

Evidence: [reports/wp10_measured_weather_gap_20261115](../reports/wp10_measured_weather_gap_20261115/README.md).
User pages: [measured weather](measured_weather.md), performance gap in the [KPI layer](kpi_layer.md).

| Check | Outcome | Scope |
|---|---|---|
| EPW → station CSV → EPW, all irradiance columns | Every field the engines read identical; Monthly_SS run identical table by table | `tests/test_measured_weather.py` |
| Leap year, gaps, time conventions | 29 February dropped and counted; short gaps filled linearly, long ones stop; conventions give the same file | Same file |
| Erbs split | Hand values in the three ranges; direct on horizontal + diffuse = global at every hour | Same file |
| Split against the files' own direct and diffuse (no threshold) | DNI −37.2 % (Venice), −6.9 % (DRYCOLD); heating +0.6 to +12 %, cooling −7.7 to +5.2 % in the runs checked | `split_validation.json` |
| Solar timing diagnostic | Venice best shift +30 min, DRYCOLD −30 min, as in the planning check | Same files |
| Alignment and gap KPIs | E11, C5, E4 (CV(RMSE), NMBE with p = 1) equal hand calculations; partial months, civil clock, 14 rejections | `tests/test_alignment.py` |
| Recipe weather → energy → align → KPI | Runs in one command; round-tripped weather reproduces the forward run | Same file |
| No behaviour change | Monthly_SS against WP0: 40 of 40 tables byte-identical; BESTEST 600/900 with the original file against WP11: 16 values, difference 0.0 | `compare_*.json` |
| Complete main suite | **1117 passed, 1 skipped, 3 subtests passed** (1050 + 67 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP9 recipe runner — 15 November 2026

Evidence: [reports/wp9_recipe_20261115](../reports/wp9_recipe_20261115/README.md). User page: [recipes](recipes.md).

| Check | Outcome | Scope |
|---|---|---|
| Facts → forward → KPI recipe against the three commands run by hand | Every table identical; `kpis.csv` and `coverage.csv` byte-identical | `tests/test_recipe.py` |
| Forward → inverse → KPI, and a pipeline stage | Each stage equals its command run by hand | Same file |
| Failure rule | Stage 2 failure keeps stage 1, stage 3 `not_run`, exit code 1; disabled stage `skipped` | Same file |
| Rejections before anything runs | 18 stage cases (unknown type, forward or disabled reference, bind field absent, …) and 5 header cases | Same file |
| No behaviour change | Forward stage of the example recipe against WP0 `energy_mss`: 40 of 40 tables byte-identical | `compare_forward_vs_wp0_energy_mss.json` |
| Complete main suite | **1050 passed, 1 skipped, 3 subtests passed** (1018 + 32 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP8 inverse-model and M&V KPIs — 15 November 2026

Evidence: [reports/wp8_mv_kpis_20261115](../reports/wp8_mv_kpis_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Guideline 14-2023 Annex B example (Table B-1) | 77.79 units, 33.8 % (published 77.8, 34 %) with the annex's t = 2.634, which is t(1 − α/4); 65.81 units, 28.6 % with the two-sided 95 % t | `tests/test_mv_kpis.py`, `annex_b_example.json` |
| Native Student-t quantile | Within 1e-9 of scipy on 162 points | Fixture from the oracle environment |
| Synthetic M&V case | E3, E2, C4, EC4, E4, E5, E6, OR5 and R5 equal hand calculations from the run outputs; sign of savings checked | 5p_monthly fitted on 2022, 2023 reduced by 10 % |
| Rejections | Failed run; reporting run with another meter boundary or clock; reporting run that did not use the fit models | Same file |
| Complete main suite | **1018 passed, 1 skipped, 3 subtests passed** (1002 + 16 new) | |
| OpenDSM tests with the isolated worker | **9 passed** | |

## WP7 OpenDSM daily backend — 15 November 2026

Evidence: [reports/wp7_opendsm_daily_20261115](../reports/wp7_opendsm_daily_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Daily model in the pinned worker | Fails without a fix under numpy 2.5.4; scoped compatibility step added and recorded ([OpenDSM compatibility](opendsm_compatibility.md)) | OpenDSM 1.2.7 |
| Synthetic recovery | Validation CV(RMSE) 1.22 % on 365 days | `configs/inverse_daily_example.json` |
| Held-out targets ×10, reload without targets | Predictions identical | Real worker tests |
| Acceptance policy | Three-limit policies still load; a daily run needs a daily limit | `tests/Inverse_models/test_opendsm_daily.py` |
| Complete main suite | **1002 passed, 1 skipped, 3 subtests passed** (998 + 4 new) | |
| OpenDSM tests with the isolated worker | **9 passed** (5 + 4 new) | |

## WP6 method registry (no behaviour change) — 15 November 2026

Evidence: [reports/wp6_method_registry_20261115](../reports/wp6_method_registry_20261115/README.md);
registry: [method registry](method_registry.md).

| Check | Outcome | Scope |
|---|---|---|
| Five-building energy runs repeated | Identical to WP0 (320 and 40 tables, difference 0.0) | `scripts/compare_runs.py` |
| 5P inverse example refitted | Predictions, metrics and model tables byte-identical | `configs/inverse_5p_example.json` |
| Complete main suite | **998 passed, 1 skipped, 3 subtests passed** (983 + 15 new) | Five OpenDSM tests run separately |
| OpenDSM tests with the isolated worker | **5 passed** | Worker built from `requirements-opendsm-verified.txt` |

## WP5 comfort KPIs (PMV, adaptive comfort, overheating) — 15 November 2026

Evidence: [reports/wp5_comfort_20261115](../reports/wp5_comfort_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Native ISO 7730 kernel against `pythermalcomfort` 4.8.1 | Largest difference 0.003 PMV, 0.15 PPD on 2000 cases; published library cases reproduced; limit cases flagged | Fixture `tests/fixtures/pmv_reference.csv`, made in a separate environment |
| Simulated against sensor path on identical series | Same IEQ1 and IEQ4 values, status and coverage | `tests/test_comfort.py` |
| Calendar, gaps, missing radiant temperature, UTC offsets, clock changes, EN 16798-1 categories | Pass | Same file |
| Comfort KPIs of the five-building Dynamic_RC runs | Computed; PMV coverage about 98 % | WP0 run, 5R1C and 7R2C |
| Complete main suite | **983 passed, 1 skipped, 3 subtests passed** (970 + 13 new) | Five OpenDSM tests deselected |

## WP4 KPI input workbook — 15 November 2026

Evidence: [reports/wp4_kpi_workbook_20261115](../reports/wp4_kpi_workbook_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Example workbook compiled back | Equal to the hand-written example files | `tests/test_kpi_workbook.py` |
| Rejections | Formula, renamed or extra header, value outside the table, numeric identifier, invalid number, choice or date, missing required value, duplicate identifier, inverted PMV band | Same file |
| Reference-area override | Feeds intensities alone; stops the run when it disagrees with `building_facts.csv` | Same file |
| Complete main suite | **970 passed, 1 skipped, 3 subtests passed** (954 + 16 new) | Five OpenDSM tests deselected |

## WP3 KPI sources: pairs, recorded values, targets, E12, assets — 15 November 2026

Evidence: [reports/wp3_kpi_sources_20261115](../reports/wp3_kpi_sources_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Hand-calculated E12 (with and without a heat pump), paired savings, asset KPIs, payback, recorded rows, targets at boundaries, compliance | Pass | `tests/test_kpi_layer_wp3.py` |
| Rejections | Pairs with different sample, weather, boundary or buildings; recorded rows with wrong unit, date, status, value or duplicate; malformed targets; `k_exp` other than 0 | Same file |
| Independent recomputation | 284 rows including E12 and paired savings, largest relative difference 1.9e-14 | Five-building Monthly_SS baseline against a PV retrofit |
| Catalogue against the Synoptic sheet | Identical (99 rows, 72 active) | `scripts/check_kpi_catalogue.py` |
| Complete main suite | **954 passed, 1 skipped, 3 subtests passed** (915 + 39 new) | Five OpenDSM tests deselected |

## WP2 KPI core — 15 November 2026

New command `dt-kpi` with the catalogue `configs/kpi_catalogue.csv`
([KPI layer](kpi_layer.md)); no solver or energy code changed. Evidence:
[reports/wp2_kpi_core_20261115](../reports/wp2_kpi_core_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Catalogue against sheet `Synoptic_All_KPIs` | Identical: 70 codes, names and families | `scripts/check_kpi_catalogue.py` |
| Hand-calculated KPIs and rejections | Pass | Synthetic two-building run, `tests/test_kpi_layer.py` |
| Against `scripts/postprocess_energy.py` | Grid import and intensity equal to 1e-12 | Five-building Monthly_SS run |
| Independent recomputation | 613 rows, largest relative difference 3.8e-16 | WP0 run, six forward-model selections, `scripts/verify_kpis.py` |
| Complete main suite | **915 passed, 1 skipped, 3 subtests passed** (868 + 47 new) | Five OpenDSM tests deselected |

## WP1 building facts export — 15 November 2026

New command `dt-building-facts` ([contract](building_facts.md)); no solver or
preprocessing code changed. Evidence:
[reports/wp1_building_facts_20261115](../reports/wp1_building_facts_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Hand-calculated rectangle, adiabatic exclusion, coefficient limits | Pass | `tests/test_building_facts.py` |
| GeoJSON against tabular route | Identical values; only the `source` label of the derived coefficient differs | Five example buildings, and a copy with `NetFloorCoeff` 0.85 |
| `ua_envelope_W_K` against the solvers | Equal to the Monthly_SS 5R1C `UA_tot` of every zone (1e-12 relative) | Five example buildings |
| Complete main suite | **868 passed, 1 skipped, 3 subtests passed** (851 + 17 new) | Five OpenDSM tests deselected |

## WP0 baseline — 15 November 2026

Frozen reference for the v0.7.0 work packages; version 0.6.0, no existing source
changed. Evidence: [reports/wp0_baseline_20261115](../reports/wp0_baseline_20261115/README.md).

| Check | Outcome | Scope |
|---|---|---|
| Fresh main environment from `requirements-main-verified.lock.txt` | `pip check` clean; CPython 3.12.10, 26 locked packages | Windows 11 x64; source execution with `PYTHONPATH=src` |
| Complete main suite | **851 passed, 1 skipped, 3 subtests passed** (840 existing tests unchanged + 11 new for `scripts/compare_runs.py`) | Five OpenDSM tests deselected; the skipped test is the full BESTEST matrix |
| Five-building `engine=all` and `Monthly_SS` `diagnostics=core` energy runs | Complete; 320 and 40 CSV tables, hashes in `baseline.json` | `configs/example.json` with `configs/energy_example.json` |
| Each run repeated from scratch | Identical tables, maximum absolute difference 0.0 | Compressed interval tables compared after decompression (the gzip header holds a write time) |

Later work packages marked "no behaviour change" compare their repeat of these
two runs with `outputs/wp0_baseline/` using `scripts/compare_runs.py`.

## ASHRAE 140-2007 BESTEST comparison of Dynamic_RC — 14 November 2026

Comparative test against other simulation programs on the Standard's test building;
version 0.6.0, no solver code changed. Method, input equivalences, results and
limits are in the [BESTEST report](bestest_validation.md).

| Check | Outcome | Scope |
|---|---|---|
| 13 cases, 7R2C, table-based input set S1 | 40 within range, 3 borderline, 1 outside, of 44 classified outputs | Cases 600, 620, 640, 650, 900, 920, 940, 950 and four free-float cases; one step per hour |
| 13 cases, 5R1C, input set S1 | 33 within, 5 borderline, 6 outside | All six outside values are in the high-mass cases |
| Case 195 (one reference program) | Heating +17 % (5R1C) and +21 % (7R2C) | Exterior emittance 0.1 cannot be represented |
| Complete main suite | **840 passed, 1 skipped, 3 subtests passed** (807 existing tests unchanged + 33 new; the skipped test is the full matrix) | Five OpenDSM tests deselected: nothing used by the worker changed |
| Full matrix re-simulated | 384 recorded values reproduced to 1e-6 | Both input sets, both networks, 1 and 4 steps per hour |

Evidence: [reports/bestest_20261114](../reports/bestest_20261114/README.md). This is
a program-to-program comparison, not measured-building validation, and it does not
cover the monthly solvers.

## Physics corrections, version 0.6.0 — 12 November 2026

| Check | Outcome | Scope |
|---|---|---|
| Complete suite, locked environments | **812 tests plus 3 subtests passed** (807 main + 5 real OpenDSM); zero failures, errors or skips | Includes 35 new correction tests; three snapshot totals updated with previous values kept in comments |
| Independent checks | 19 PASS, 0 DEVIATION, 1 INFO | ISO 13786, TEASER/VDI 6007, U_c, operative temperature, battery, collector |
| Before/after on the five examples | Heating +0.0 … +3.9 %; cooling mostly −8 … +4 % (fixed-utilisation VBDD down to −60 % on small totals) | Both editions, all engines; [record](physics_corrections_20261112.md) |
| Monthly workbooks, new v0.6.0 edition | Generator reproduced both v0.5.1 editions exactly (132,470 cells); v0.6.0: native Excel 0 formula errors, 83,640 live monthly comparisons with 0 mismatches, all check rows PASS, only planned cells changed | [Edition](../spreadsheets/v0.6.0/README.md), [record](../reports/workbooks/verification_v060_20261112.json) |

JUnit: [main](../reports/review_20261112/tests-v060-main.xml),
[OpenDSM](../reports/review_20261112/tests-v060-opendsm.xml).

## Independent engineering review — 12 November 2026

| Check | Outcome | Scope |
|---|---|---|
| Complete suite in freshly built locked environments | 777 tests plus 3 subtests passed (772 main + 5 OpenDSM); zero failures, errors or skips | Python 3.12.10; both environments equal the lock files |
| Independent physics checks | 11 PASS, 7 DEVIATION, 6 INFO | Re-implemented ISO 13786, NOAA solar position, analytic RC steady states and conservation; impact runs on the five examples |
| Open physics deviations | ISO 13786 film placement and VDI 6007 layer orientation (high), opaque-solar U value and optional battery accounting (medium), operative-temperature weights and legacy collector curve (low) | Not yet corrected; see the review's recommendations |
| Six monthly workbooks | 83,640 stored and 83,640 live native-Excel values match fresh Python; 0 formula errors; metadata-only provenance update | [Record](../reports/workbooks/verification_20261112.json) |

## Reusable workflow implementation evidence

| Check | Outcome | Scope |
|---|---|---|
| Complete suite | 777 tests plus 3 subtests passed; 780 JUnit records; zero failures, errors or skips | Includes five real OpenDSM tests and 26 new reusable-tool tests |
| Default before/after comparison | 320 CSV tables, maximum absolute difference 0.0; exact categories and inventory | Fresh five-building, all-engine runs using the archived and updated source |
| Core/full comparison | 317 retained CSV tables, maximum absolute difference 0.0 | All solver families; three sensitivity CSVs deliberately omitted in core |
| Sampled example and post-processing | Six completed jobs, three paired samples, 36 KPI rows; verified resume | Supplied recipe with explicit seed, scenarios and criteria |
| Five-building KPI example | 12 complete building/portfolio KPI rows | Explicit Monthly_SS selection and reviewed fixture areas |
| Independent checks | Simplified model smoke and LCC/LCA/Circularity benchmark checks passed | Saved workbook values checked; no new native Excel recalculation |

See the [implementation and backup report](implementation_20261112.md),
[reusable-tool guide](reusable_tools.md) and
[compact validation record](../reports/implementation_20261112/validation.json).
The successful full run used a fresh short temporary path on Windows and a
working isolated OpenDSM environment; captured versions are linked in the report.

## Earlier architecture review evidence — 11 November 2026

| Check | Outcome | Scope |
|---|---|---|
| Pre-change main suite | 743 tests plus 3 subtests passed | Five OpenDSM tests deselected |
| Final main suite | 746 tests plus 3 subtests passed; 749 JUnit records; zero failures, errors or skips | Three new aggregation invariants; five OpenDSM tests deselected |
| Focused energy/VBDD suite | 52 tests passed | Changed computation paths |
| Fresh five-building, all-engine before/after comparison | 320 CSV tables, zero numeric differences, exact categories and matching inventory | Original inputs, including both dynamic networks and monthly alternatives |
| Preserved independent simplified model | Passed | Bounds, balance, renewable caps and signature-calibration structure |

See the [critical review](critical_review_20261111.md),
[compact environment/test/performance evidence](../reports/architecture_review_20261111/validation.json)
and [full table comparison record](../reports/architecture_review_20261111/reproduction.json).
Detailed local logs, JUnit, source snapshots and runs are in `outputs/review/`.
The original `PACKAGE_VALIDATION.json` and `PUBLICATION_MANIFEST.json` (moved unchanged
to [reports/package_20261111](../reports/package_20261111/README.md) on 16 November 2026)
and the workbook manifests remain historical records. No workbook recalculation or new measured-building validation
is claimed. That review used Python 3.12.14 with its captured dependencies,
not a recreation of the original lock. The old OpenDSM worker's base interpreter
was missing at that time; the 12 November run restored a working worker as
described above.

## Earlier recorded checks

| Evidence | Recorded outcome | Inspect |
|---|---|---|
| Complete local suite after characterisation input addition | 748 tests plus 3 subtests; 751 JUnit records; no failures, errors or skips | [JUnit — optional archive](validation_archive.md), [input verification](<../reports/asset_characterisation_20261111/verification.json>) |
| Characterisation workbook input feature | Two Excel input workbooks, 27 focused checks, existing LCC/LCA/MCI benchmarks reproduced; native Excel tables/IDs intact | [Input guide](<asset_characterisation.md>), [verification](<../reports/asset_characterisation_20261111/verification.json>) |
| Earlier naming harmonisation suite | 721 tests plus 3 subtests; 724 JUnit records; no failures, errors or skips | [JUnit — optional archive](validation_archive.md), [workbook/naming review](<naming_and_workbook_review.md>) |
| Prior 9 November footprint suite, main and isolated worker available | 720 tests plus 3 subtests; 723 JUnit records; no failures, errors or skips | [JUnit — optional archive](validation_archive.md), [summary — optional archive](validation_archive.md) |
| Footprint matrix | 36 Monthly_SS energy jobs: six shapes, 1/2/3 zones, both formats; all 18 declared pairs match exactly | [Numerical results/report — optional archive](validation_archive.md), [run log — optional archive](validation_archive.md), [assertions — optional archive](validation_archive.md) |
| Shape-specific tests | 92 checks, including both dynamic networks and all monthly families, geometry, courtyard/shading and sequential input controls | [Scope and commands](<parametric_footprints.md>), [full-suite JUnit — optional archive](validation_archive.md) |
| Rectangle preservation and documented U example | Forty varied rectangle features match the preceding factory exactly; single-U preparation and energy calculation complete | [Supplemental evidence — optional archive](validation_archive.md) |
| Resumption and provenance | All 36 shape jobs reused with verified fingerprints and attempt-file hashes | [Resume evidence — optional archive](validation_archive.md) |
| Preserved independent Monthly_SS_simplified | Verification check passed | [Console evidence — optional archive](validation_archive.md) |
| Earlier generated rectangle matrix | Six all-engine jobs: 1/2/3 zones in both formats; three exact route pairs at the preceding source state | [Run log — optional archive](validation_archive.md), [assertions — optional archive](validation_archive.md) |
| Earlier original five-building datasets | Two all-engine jobs; exact route pair at the preceding source state | [Run log — optional archive](validation_archive.md), [assertions — optional archive](validation_archive.md) |
| Earlier quick-start plan | Two Monthly_SS jobs; exact route pair at the preceding source state | [Run log — optional archive](validation_archive.md), [assertions — optional archive](validation_archive.md) |

Current shape values are retained as [annual CSV — optional archive](validation_archive.md)
and [monthly CSV — optional archive](validation_archive.md), with per-job/zone links
in the [footprint report — optional archive](validation_archive.md).
Earlier all-engine values remain in the [original numerical-results index — optional archive](validation_archive.md):
annual/monthly totals, per-zone results, per-run reports and case details.
Logs, assertions and JUnit are verification evidence, not substitutes for those
numerical tables. See [how to select the next test](<sequential_validation.md>).

## Supported scope and limits

| Area | Present status / boundary |
|---|---|
| Main environment | Recorded Windows/Python 3.12 dependency sets; follow [installation](<installation.md>). Other platform/version combinations need qualification |
| Geometry | [Rectangle/L/H/T/U/courtyard generator](<parametric_footprints.md>); existing projected GeoJSON polygons/holes/multipolygons; normalized tabular inputs |
| Explicit zoning | 1/2/3 independent floor groups with retained interface mass and group elevations; absent zone count retains legacy behaviour |
| Zone coupling | Interzone heat/airflow exchange is not modelled. Building-wide envelope/systems and per-zone schedules remain the assignment scope |
| Shared sensible energy comparisons | Tested input-route parity and analytical balances; different methods/representations are not universally equal |
| Sequential studies | New forward jobs, private inputs, file-order execution, failure isolation, verified resume and declared pair assertions |
| Sampling and KPIs | Explicit seeded paired designs and constraints; complete-year grid-import intensity/savings; aligned coincident peaks. See [reusable tools](reusable_tools.md) |
| Advanced workflows | Inverse analysis and compatible energy reuse use existing specialist runners. The study wrapper does not rebind inverse/reuse templates |
| Assets | Auto/direct inventories and imported external LCC/LCA/MCI totals; no inventory-to-solver sizing or automatic standalone valuation |
| Moisture and shading | Existing tests/evidence retained. New three-zone moisture is not independently qualified by the sensible zone-loop tests. Group-height shading tests do not establish independent urban solar accuracy |
| Calibration | `dt-calibrate` (since 0.7.0) adjusts global study inputs against one meter series with a holdout: infiltration, set points, window-to-wall ratio, PV and solar-thermal roof fractions and parametric dimensions. See [calibration](<calibration.md>) |
| Deferred features | Calibration of construction, thermal-capacity and plant parameters, arbitrary correlated sampling and probabilistic summaries, parallel workers, persistent preprocessing cache, zone-specific HVAC dispatch and new daylighting/roof-glazing models |

## Historical evidence is not a current strict reproduction pass

The frozen [shared-energy report — optional archive](validation_archive.md)
predates preceding moisture/shading changes. The latest audit found matching
sensible/energy results, while dynamic humidity/AHU-latent diagnostic columns
in ten detailed tables differ, and two shading exports are additional. Prepared
snapshot paths/hashes also differ by design. The strict historical reproduction
command therefore does not currently pass unchanged; `--allow-code-changes`
does not waive numerical or file-inventory differences.

Consult the [disclosed audit — optional archive](validation_archive.md)
and [implementation report — optional archive](validation_archive.md)
before choosing a regression baseline. Do not overwrite references or edit
expected values to conceal an input/algorithm change.

## Evidence archive

| Date/source state | Purpose |
|---|---|
| [October cleanup record — optional archive](validation_archive.md) | Earlier repository/artifact organization |
| [15 October code audit — optional archive](validation_archive.md) | Audit of the source state available at that time |
| [22 October reliability review — optional archive](validation_archive.md) and [following implementation — optional archive](validation_archive.md) | Earlier forward/inverse/reliability evidence |
| [Moisture methods/evidence](<moisture.md>), [shading methods/evidence](<shading.md>) | Dedicated feature scope and retained verification |
| [Native Excel validation](<../reports/workbooks/workbook_validation.md>) | Preserved workbook calculation/preservation evidence; not a new native recalculation on every Python run |
| [9 November sequential implementation — optional archive](validation_archive.md) | Pre-footprint source state: zoning/study implementation, 631 JUnit records and all-engine matrices |
| [9 November footprint extension — optional archive](validation_archive.md) | Current shape, full-suite and sequential numerical evidence |

Software consistency, limiting cases and cross-model comparisons do not by
themselves establish measured-building accuracy or normative compliance.
For choosing among available forward families and inverse backends, use
[solver selection](<solver_selection.md>). A shared input/report interface supports
comparison; it does not establish universal numerical equivalence or rank accuracy.

## Maintaining this page

After a code change, retain a new dated evidence bundle with command settings,
environment, JUnit, manifests, comparison assertions and direct numerical-result
links. Update this page's date/links only after those checks complete. Keep
counts here and in the underlying dated evidence rather than copying them into
every tutorial. Documentation-only edits need link/example checks and a record
that source/configuration/reference data remain unchanged.
