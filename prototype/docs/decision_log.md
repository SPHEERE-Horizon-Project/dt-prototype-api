# DT-Prototype decision log

## 2026-11-25: folder cleanup; case-study template moved into the repository

Owner's request. Version unchanged (0.7.0); no code or calculation changed. Generated
`outputs/`, `data/private/` (the DRYRUN_20261118 trial run) and caches were deleted; `reports/`,
`spreadsheets/` and `comparison_report.md` were kept. After the cleanup the main selection
(`-m "not opendsm and not bestest"`) gave 1338 passed, 24 deselected, 3 subtests passed.
The case-study template, kept outside the repository since 18 November, now ships with it:
`templates/case_study/CASE_ID/` (bridge calibration, two years of monthly meter data,
reference year), its dry runs in `reports/case_template_dryrun_20261118/` and
`reports/case_template_bridge_dryrun_20261119/` (files unchanged apart from the path notes at
the top of the three READMEs), and the workflow in `docs/case_study_workflow.md`. The workflow
replaces the case-study plan of 18 November (now in the project archive outside the
repository) and records that WP-C1 is not needed (bridge `periods` and `holdout_months`) and
that WP-C2 (scale overrides) is done. The surrogate calibration analysis (S1–S4) stays outside
the repository, in the archive.

## 2026-11-20: OpenDSM replaces a classical TOWT and a native daily change-point implementation

Owner's decision, also stated in the SPHEERE guidelines (`guidelines_2.md`, Section 5.3).
Version unchanged (0.7.0). The time-of-week-and-temperature (TOWT) role of Level 1 is
filled by the OpenDSM hourly and daily baselines (`opendsm_hourly`, `opendsm_daily`), so no
native TOWT model will be developed. The method registry gains the status `superseded` and
a `replaced_by` field (checked: only superseded methods have it, and it must name
implemented methods of the same role); `towt` changes from `planned` to `superseded`, replaced
by `opendsm_hourly` and `opendsm_daily`. Selecting `towt` as an inverse backend is still
refused, and the message now names the replacements. The notes of KPIs E7, E8 (variant ids
`towt` kept, so settings and outputs are unchanged) and E10 say that their coefficients or
baseline are to come from OpenDSM. `cp_daily` (native daily change-point model) is likewise
`superseded`, by `opendsm_daily`, at the owner's request the same day. ARX/ARMAX models are a
possible later module, not needed now: the 5P regression, OpenDSM and the bridge
calibration support calibration. No calculation changed. `tests/test_method_registry.py`
updated to the new expectations; the test suite was not run, at the owner's request.
Evidence: `reports/towt_opendsm_20261120`.

## 2026-11-20: asset names without "insulation"

At the owner's request: an envelope asset can be the whole component (for example the
facade), not only its insulation. Version unchanged (0.7.0). Asset ids `facade_insulation`,
`roof_insulation`, `basement_insulation` become `facade`, `roof`, `basement`; categories
`envelope.wall|roof|ground.insulation` become `envelope.wall|roof|ground`; display names drop
"insulation" ("Facade", "Roof", "Basement / ground"; "Façade", "Basement" in the worked example
and the LCA/LCC benchmark). Hard rename: the old ids are not accepted as aliases, so a project
file that uses them must be updated. Changed: the catalogue and quantity example configs, the
LCA/LCC benchmark cases and READMEs, two docs, five workbooks (edited in their XML parts, so
formulas and saved values are kept), the workbook manifest hashes and two lines of
`tests/Assessment/test_quantities.py` (owner approved). Physical uses of "insulation" are
unchanged. No calculation changed. Evidence: `reports/asset_names_20261120`.

## 2026-11-20: calibration card, cross-check note as a sentence

Finding 1 of the case-template dry run, fixed at the owner's request. Version unchanged
(0.7.0). `card.py` shows the inverse-sd note of the cross-check as a sentence of its own
(capital first letter, final full stop) instead of joining it in lower case to the line before.
The note in `reference_check.json` and `calibration_card.json` is unchanged; no calculation
changed. +1 test. Evidence: `reports/bridge_card_wording_20261119`.

## 2026-11-19: decisions D1–D5 of the five-building verification, implemented

The owner accepted the recommendations. Version unchanged (0.7.0).

- **D1, robust covariance.** New `bridge.covariance`: `auto` (default), `robust` or `model`.
  - `auto` uses the HC3 sandwich for OLS without priors. It uses the model covariance for
    `wls_relative` (the noise is stated) and with priors (the posterior).
  - Both covariances are written to `estimate.json`. The chosen one feeds the intervals,
    Type B, B4 and B6.
  - Default outputs change for OLS runs: standard errors and regions are now the robust ones.
    No existing test changed.
- **D2, holdout against the prediction band.** `bridge/holdout_band.json`:
  - prediction sd² = J Cov Jᵀ + meter noise, at least 0.1 % of the prediction;
  - a χ²(0.95; n) test, with the warning `holdout_outside_prediction_band`.
  The Guideline 14 holdout rule and its outcome are unchanged, and both appear on the card.
- **D3, excluded-month misfit.** Months excluded as `independent_of_parameters` are checked
  against the meter's relative noise; the warning is `excluded_month_misfit`.
  - The noise is stated, or the used months' pooled variance over their mean squared
    prediction, at least 2 %.
  - Thresholds 5σ per month and 5σ/√n on the mean, chosen on the campaign rows: no flag in 200
    noisy runs with correct inputs (1 in 225 overall, a real weather-approximation misfit),
    and every wrong-AHU-flow misfit of 10–14 % flagged.
  - Two simpler estimators were rejected: a median over the used months (10 % false flags) and
    a median over all months (fails with one measured year, where the misfit months are the
    majority).
- **D4, consistency at a bound.** `indirect.run` reports `at_bound` instead of `converged` when
  the auxiliary estimate on the measured data, or on the final engine run, is at a bound.
  `consistency_unreliable` is warned when the step did not converge to an interior point or
  the binding matrix was not computed.
- **D5, DHW with solar thermal.** The refusal is kept. Its message now says that the collector
  regime can change, and what to do.

Evidence: the verification campaign rerun with these changes in
`reports/bridge_verification_20261119/after_d1_d5/`.

## 2026-11-19: bridge verification on the five documented buildings (session 6); six findings for the owner

Synthetic verification (known truths at 0.7.0), not empirical validation: 209 calibrations
(V1–V5) plus 100 diagnostic runs, `scripts/verify_bridge_five_buildings.py`. No source file
changed, and no tolerance was widened. What passed:

- noise-free identity on all five buildings (AHU coil consistent);
- B4 on every building against a 5R1C truth;
- the V5 flow recovery (1.300);
- the V4c meter-efficiency result.

Findings, each with its cause; the decisions are the owner's (D1–D5 in the evidence README):
1. Under 3 % multiplicative noise, OLS under-covers where monthly consumption varies widely:
   joint coverage 0.88 overall, 0.65 on building 1. `wls_relative` gives 0.96 (diagnostic).
2. The holdout rule (p = 1, 2 months) rejects the truth itself in 26 % of noisy holdouts;
   calibrated models are rejected in 38 %.
3. A Monthly_SS calibration cannot absorb an engine difference in the AHU coil: 0–16 % absorbed
   on buildings 20 and 21, against 80–99 % in the zone path. This corrects an expectation of
   the brief, not the code.
4. With the AHU flow fixed and wrong (O1), the summer misfit (up to 18 %) is not flagged: those
   months are excluded as `independent_of_parameters` and no check reads their residuals.
5. B4 reports `converged` at a bound with a singular binding matrix (flow free, buildings 20
   and 21), because the auxiliary estimate is clipped at the same bound. A prior on the flow
   avoids it.
6. `dhw_scale` with solar thermal is refused on building 21 (regime change in July), as
   designed.

Evidence: `reports/bridge_verification_20261119/`.

## 2026-11-19: reference-year band, cross-check and calibration card (session 5, B6 + B7)

**B6: the calibrated result on the reference year with an uncertainty band.**
- The value at the estimate is the reference run of the calibrated engine, the same run as
  `frozen_run`.
- Sensitivity J_ref:
  - monthly engines: the bridge algebra on the reference year, with the series attributed from
    the reference run itself. **No extra engine run**, so the existing budgets stay valid;
  - other engines: one engine run per parameter (balance paths linearised), counted in the
    budget. The minimum budget grows by P for those engines.
- Bands: statistical J Cov Jᵀ with t; meter efficiency at the two Type B estimates (mapped
  through the binding matrix after B4), as a standard uncertainty; combined √(u_stat² + u_B²)
  with the same t. The band is **kept as planned** (user decision, 19 November): model form and
  the weather approximation are reported beside it, never added.
- **Model-form note (user request):** for Dynamic_RC and any engine that differs from the
  bridge algebra, the output and the card state that the band covers the parameter and
  meter-efficiency uncertainty only. The model-form uncertainty may be larger, so the band is
  a lower bound. They give the result at the auxiliary estimate as an indicator of its size:
  2.1 % of the annual gas on the 5R1C test truth, against a combined u_c of 3.1 %.
- The meter energy and the useful heat are reported separately. The useful-heat Type B term
  is 40–2 300 times the meter one on the parametric example, so the meter band is read for the
  normalised consumption and the useful-heat band for the demand.
- Cross-check `bridge.reference_check`: a dt-inverse-models predictions file, or
  `{predictions, model_id, annual_sd_kWh}`. The inverse models write no prediction
  uncertainty; it is never assumed. Without it the test uses the bridge band alone. In the
  worked example the 5P normalisation is 1.4 % low and is flagged `inconsistent` (a warning,
  not an error).

**B7: calibration card.** `calibration_card.json` and `.md` in the output root of every bridge
run, listed in `output_hashes`. Every number is copied from a named file.

**Recipe paths:** `periods[].weather.*`, `bridge.inverse_artifact`, `bridge.reference_check`
(and `.predictions`), plus `bridge.submeters.observations`. The last one was not in the brief:
without it a relative sub-meter path in a recipe would not resolve.

`extract.attribution` takes an optional `model` label (default Monthly_SS, unchanged), so that
B6 can read the reference run of the calibrated engine.

Evidence: `reports/bridge_b6_b7_20261119/`; worked example `docs/bridge_calibration_example.md`.

## 2026-11-19: consistency step for dynamic engines and coefficient bridge (session 4, B4 + B5)

**B4: indirect inference with the bridge estimator as the auxiliary model.**
- `bridge.consistency` is `auto` (on for engines other than Monthly_SS and Monthly_SS_VBDD), `on`
  or `off`. Earlier, dynamic engines were refused unless `off`.
- Fixed-point update θ_{k+1} = θ_k + (θ̂₀ − θ̃(θ_k)). The binding matrix comes from finite
  differences, and Cov = B⁻¹ Cov_aux B⁻ᵀ.
- Stop rule: 0.05 standard errors, as briefed, **and at most 0.2 % of the bound range**.
  Against a noise-free 5R1C truth the auxiliary standard errors are inflated by the model-form
  misfit (1.8 K on the set point). With 0.05 standard errors alone the step stopped at
  20.91 °C; with the floor it reaches 20.999 °C.
- Results: 5R1C truth (0.8, 21.0) → bridge alone (0.59, 22.81) → consistency step (0.801,
  20.999). With Monthly_SS the step is the identity.
- `model_form.csv` and the engine flags are written for every engine.

**B5: coefficient bridge from a 5p_monthly artifact.** The brief's design (refit the
simulated side with a 0.01 °C change-point grid and match the change point) was not workable:
- the 5P searches both change points jointly, so 0.01 °C means about 1.4 million combinations
  per fit;
- a grid change point is piecewise constant, so a Newton step cannot steer it. In a trial the
  fit matched base and slope with the change point one cell off, at 0.83 ach / 20.53 °C;
- a continuous refinement on the simulated side alone was inconsistent with the grid target
  and stalled.

Adopted instead: the auxiliary model of both sides is the 5P regression **with the artifact's
change points held fixed**. It reproduces the artifact's base and slopes exactly at the truth,
and it is smooth in the parameters.
- Noise-free recovery is exact with grids of 0.1 °C and 0.5 °C. A coarse grid is warned
  (efficiency, not consistency).
- Monthly engines only (dynamic engines: calibrate on the meter with B4). No sub-meters, no
  priors.
- Uncertainty "not available": the artifact carries no covariance.
- OpenDSM artifacts are refused.

Two configuration cases of earlier sessions were replaced as planned. They asserted the
interim refusals of `consistency: on` and of dynamic engines.

Evidence: `reports/bridge_b4_b5_20261119/`.

## 2026-11-19: bridge calibration with priors (session 3, B3)

**Priors:**
- `parameters[].prior = {mean, sd}`: Gaussian, truncated to the bounds; no defaults (A3).
- The estimate is the MAP; the posterior covariance is (JᵀWJ + diag(1/sd²))⁻¹.
- Several parameters per group are accepted when each has a prior.
- Reports: posterior and shrinkage per parameter; allocation within groups against the
  linear-Gaussian closed form; `estimate_data_only.json` (A2).

**New parameters:**
- `dhw_scale` acts through a DHW term. The coefficient is piecewise: 1/(chain·η) when the
  collector limits, (1 − utilisation)/(chain·η) when demand limits.
- `heating_generation_scale` acts through the delivered part of the heating coefficients.
- Both are checked by the verification run. When the generation scale is calibrated, the
  meter-efficiency Type B term is replaced.
- The Type B term now scales only the heating-path coefficients. For gas meters this is
  identical to before; on electricity meters the cooling paths are no longer scaled.

**Findings:**
- **The closed-form allocation is exact only when the data fix nothing but the group's
  quantity.** That holds on a collinear model (1e-8). On the parametric example with 3 %
  noise the data also inform the split between infiltration and the opaque U scale
  (shrinkage 0.41 against 0.23), through the solar and long-wave terms of opaque surfaces.
  The MAP split was 0.70 against 0.62 in closed form.
- **Noise-free data recover infiltration and the U scale separately.** The residual-variance
  floor makes noise-free data dominate any prior, which is why the brief's noise-free
  allocation test (2 %) could not hold. The test uses 3 % noise and a 0.1 tolerance, and
  the exact identity is tested on the collinear model.
- **A free parameter correlated with one member of the group couples the split.** Here the
  set point is correlated with infiltration (−0.58) and not with U, so it was fixed in that
  test.
- Two session 1 tests updated as planned: the groups test and the configuration case that
  asserted the interim "needs B3" refusals.

Evidence: `reports/bridge_b3_20261119/`.

## 2026-11-18: scale overrides (WP-C2, bridge session 2)

The owner confirmed the recommendations D4–D7 of the WP-C1/C2 plan:
- **D4:** a layered construction is scaled through one conductivity factor for all layers,
  solved so that the air-to-air U is exactly s × U.
- **D5:** one opaque factor and one window factor.
- **D6:** cooling generation and base auxiliary deferred.
- **D7:** 0 < s ≤ 10.

**What was added:**
- Seven study overrides, applied to the library entries the setup uses
  (`common/input_scaling.py`): `opaque_u_scale`, `window_u_scale`, `electric_gains_scale`,
  `dhw_scale`, `heating_generation_scale`, and the two from the AHU addendum,
  `ventilation_flow_scale` and `ahu_heat_recovery_eff` (absolute, 0–0.95).
- Each is exact (tested). s = 1 leaves the snapshot byte-identical.
- `heating_generation_scale` is refused when a technology also serves another service or a
  moisture route.

**Bridge method:**
- It now accepts the H, balance and ventilation groups.
- `dhw_scale` and `heating_generation_scale` wait for B3, because they move the remainder b
  and the coefficients a that the attribution holds fixed.
- The information-share diagnostic is now the *conditional* share
  1 − C_all,ii / C_without,ii instead of the diagonal Fisher share. The diagonal share
  credited winter months with information the flow cannot use there, because it is
  collinear with infiltration and the set point.
- One test of session 1, which asserted the interim refusal "needs WP-C2", now asserts the
  groups instead, as planned.
- The signature test with `dhw_scale` uses a 3 % parameter tolerance instead of the
  brief's 1 %. The 5P base load of the example is only partly DHW, so the method's 0.5 %
  feature tolerance allows about 1.8 %.

Evidence: `reports/wp_c2_20261118/`.

## 2026-11-18: bridge calibration, sessions B1 + B2 (`dt-calibrate --method bridge`)

The owner adopted calibration through the tool's own balance equations: the bridge
analysis and the plan of 18 November, decisions A1–A6 and I1–I9, and the AHU addendum.
The owner also asked to use sub-metering where it helps and to add equations where needed.

**What was built:**
- A third method `bridge`, objective `bridge_least_squares`, schema 1.0 with optional
  fields (`periods`, `bridge`).
- The model is `Monthly_SS_VBDD.preprocessing.prepare_building` plus `model.simulate`,
  unchanged. Its zone and AHU paths equal Monthly_SS, checked in every run.

**Changes against the plan:**
- **Meter mapping.** The meter is mapped onto four paths (zone and AHU heating and
  cooling) by **exact attribution** from one Monthly_SS run (per-service delivered/useful
  and auxiliary ratios of Energy_carriers), verified by one perturbed run. This replaces
  the plan's four-run linearisation: exact, two runs per period, and it also carries the
  cooling paths of electricity meters. A non-linear meter (PV-netted grid import) is
  refused.
- **Sub-meters in session 1.** I5 is extended: `bridge.submeters` adds series of the same
  building (heat meters, per-service meters, a second carrier) to the same objective. The
  AHU heat meter (addendum O3) and an electricity meter beside the gas meter are tested.
- **Row rule.** A month is used when its prediction depends on the parameters. This keeps
  AHU reheat months outside the heating season and drops months where reheat uses the
  cooling set point.
- **Multi-series weighting.** OLS uses one variance per series (feasible GLS).

**Unchanged:**
- The signature and sampled methods: identical candidates, holdout and frozen runs before
  and after.
- All 320 all-engine tables are byte-identical.
- The method registry gains `bridge_calibration` (page regenerated).

**Known limit:** leap years are refused, because of the forward tool's 8760-hour
contract.

Evidence: `reports/bridge_b1_b2_20261118/`.

## 2026-11-16: amendments before the upload; tests selected by marker, never skipped

After a review of release 0.7.0 the owner approved five amendments that change no result
(320 of 320 tables identical): BESTEST tests are selected by marker (`bestest`, new
`bestest_full`) and fail without the weather file instead of skipping, so that CI and
release evidence have zero skips; the calibration methods are `implemented` in the
registry; inverse and M&V KPI rows take `basis` from the source type of their series (the
catalogue value is the default); the release procedure uses only tools in the repository;
the package record of 11 November moved to `reports/package_20261111/`. Version stays
0.7.0. Evidence: `reports/review_amendments_20261116/`.

## 2026-11-15: 5R1C heat capacity corrected before the 0.7.0 documentation was finalised (WP17b)

The owner decided that the calculation without surface resistances is the correct approach
(ISO 13790 G.7; ISO 13786 clause 6, boundary layers modelled separately) and that internal
slabs must count both faces (ISO 13786 Annex A). Both 5R1C models (Dynamic_RC and
Monthly_SS, hence simplified and VBDD) now use `iso13790_capacity_kappa`: room face of every
surface, 24 h, no films. No setting was added and the 0.6.0 method is not selectable (the
WP17a script reproduces it for comparison). The change is included in 0.7.0 instead of a
new version because 0.7.0 had not been finalised; the WP15 evidence of the same morning
records the state before the correction. As for the 12 November corrections: the BESTEST
record was regenerated (0.6.0 record kept), four existing tests that pin 0.6.0 numbers were
updated with the old values in comments (owner's approval), a v0.7.0 workbook edition was
built and verified natively, and `spreadsheets/README.md` and the manifest were updated
(owner's approval). The calibration signature fit now uses a 0.1 °C change-point grid
(owner's choice): with the corrected capacity the 0.5 °C grid could not tell set points
0.5 °C apart. Evidence: `reports/wp17b_5r1c_capacity_20261115/`.

## 2026-11-15: release 0.7.0

The version moves to 0.7.0 because commands, KPIs and input formats were added; no 0.6.0
calculation changed (320 of 320 baseline tables identical), so the v0.6.0 workbook edition
stays the verified edition. Open owner decisions are listed in the release notes; the 5R1C
capacity option (WP17b) would be a calculation change and therefore a later release with a
new workbook edition. Superseded the same day by the WP17b entry above: the capacity
correction was included in 0.7.0, and the v0.7.0 workbook edition is the verified one.

## 2026-11-15: 5R1C capacity checked with the standard texts; options recorded, default kept

With the ISO 13786 and ISO 13790 texts supplied by the owner, the WP17a investigation
continued. The κ calculation is correct (Annex D examples), but the 5R1C capacity includes
the surface resistances that ISO 13790 G.7 leaves out and that the network already models
as H_ms, and internal slabs count one face twice. These two choices explain most of the gap
to 7R2C. Without the surface resistances, or with the Annex A method that ISO 13790
permits, every high-mass BESTEST output comes inside its range or to the edge of it, and
the low-mass cases stay inside or borderline. As the owner asked, the options were simulated
and recorded in the validation documents; the default is unchanged because a change moves
every monthly solver and the verified workbooks (WP17b, after the owner's decision).

## 2026-11-15: WP17a stopped for the standard texts

The 5R1C capacity investigation compares three fixed candidates. Only the present method
(C0) is defined in the repository; the ISO 13786 Annex A simplified method (C1) and the
ISO 13790 Table 12 class values (C2) need the standard texts, which are not in the project.
As the brief says, the work stopped after computing C0 for the example buildings
(`reports/wp17a_5r1c_capacity_20261115`) and waits for the texts. Nothing under `src/`
changed.

## 2026-11-15: one project workbook, compiled into the existing input files

`dt-project-workbook` compiles ten sheets into the project JSON, the tabular geometry
CSVs, the three library JSON files and the energy JSON, then reads them back with the
existing readers; it adds no second input contract. The libraries are nested and full of
optional fields, so their sheets hold one row per field (dotted path, type, value), with
24-hour profiles as one JSON cell; geometry and carriers keep fixed columns. Compiling the
tabular example reproduces the WP0 baseline exactly (320 of 320 tables). openpyxl's
16-digit float format was not exact, so the command writes the shortest exact form while
saving.

## 2026-11-15: the ideal-load split becomes an input; the default stays

`dynamic.ideal_load_convective_fraction` sets the convective share of the Dynamic_RC ideal
loads when `plants = false`; absent keeps the 0.65 of `IdealLoad`, so no result changes
(320 tables of the WP0 baseline identical). It is refused with `plants = true`, where the
system templates carry their own fraction, so one quantity never has two sources. With 1.0
the ideal route reproduces the BESTEST record of the template route, which shows the two are
the same model apart from the split. Whether the default should become 1.0 is left to the
owner, with the five-building comparison in the WP16 report. Done before WP14, as section 8
of the plan asks.

## 2026-11-15: TM52 and thermal autonomy only on free-running runs

R1 and R2 are computed only for runs whose project sets both maximum powers to 0, the
existing way to obtain a free-running building (as in the BESTEST free-float cases), so no
new run mode was added. TM52 follows the published CIBSE TM52 (2013), which is not among
the project documents and is listed for confirmation: category II upper limit, rounded
ΔT, May to September occupied hours, the three criteria and the two-of-three rule. TM52
assesses rooms, so the building value is the worst zone. R2 is the share of occupied
hours inside EN 16798-1 category II, the complement of IEQ2 on the same run.

## 2026-11-15: calibration as an orchestrator of existing steps

`dt-calibrate` prepares each candidate with `dt-prepare` overrides, runs the unchanged
forward energy layer and compares the meter through the alignment of WP10, so it adds no
physics and never edits source inputs. The search sees only the training months; the
holdout months are scored once, after the best candidate is chosen, against limits written
in the calibration file. The signature method scales each parameter by the ratio of its
5p_monthly feature (measured over simulated) raised to the inverse of an elasticity
estimated from the last two runs, with a step limit; a plain secant was tried and jumped to
a bound when two parameters interact. The sampled method reuses the seeded sampler and
the study runner. Candidates within a tolerance of the best are reported, because
different parameter sets can explain the same meter.

## 2026-11-15: measured-year weather and the performance gap on one meter boundary

A station CSV becomes an EPW through a new command rather than a second weather reader,
so the engines keep one weather contract. Global irradiance is split with Erbs (the
owner's case: global only), using the engines' own sun position at the hour centre, and
the split conserves global irradiance at every hour. The time convention stays a user
setting: the command reports a timing diagnostic and recommends a convention but never
switches. For a global-only file the recommendation uses the centroid of global
irradiance about solar noon, because a split closes by construction and the plan's
closure ratio cannot judge it. The performance gap compares a forward run with meters
only on the same carrier and meter boundary; useful demand against a meter is refused,
months follow the meter clock, and bills are not prorated. E4 against measured energy
uses Guideline 14-2023 Eq. 4-4 and 4-5 with p = 1 as the guideline sets for calibrated
simulation.

## 2026-11-15: recipes call the existing commands and never edit the given files

`dt-recipe` runs facts, energy, pipeline, inverse and KPI stages in order through the
same entry points a person would use, so a recipe adds no calculation and each stage
equals its command run by hand. Stages are linked by `bind`, which writes a resolved copy
of an inverse configuration or KPI settings file (relative paths made absolute, earlier
stage folders filled in) next to the outputs; the original files are never changed.
References may only name earlier, enabled stages, and the parent of every bound field
must already exist, so mistakes are refused before any stage runs. After a failure the
later stages are `not_run` and completed stages are kept. Loops, parallel stages and
resume are left out, as the plan says.

## 2026-11-15: M&V KPIs and the Guideline 14-2023 savings uncertainty

Savings are the frozen baseline model's prediction minus observed energy, on the common
eligible reporting support, from a fit run and a reporting run that used its saved
models (checked by hash, clock and series identity). R5 follows Annex B of ASHRAE
Guideline 14-2023 as the owner chose (B-28, B-30 to B-33). The annex example is
reproduced (77.8 units, 34 %) only with t = 2.634, which is t(1 − α/4) for 10 degrees of
freedom rather than the two-sided 95 % value 2.228; the t convention is therefore a
setting (`two_sided` by default, `annex_b_example`) for the owner to confirm. E5 on a heat
basis multiplies the metered-energy slope by a stated useful-heat factor; the plan's
wording ("divides by a seasonal efficiency") gives the same result only if efficiency
is defined as input over output.

## 2026-11-15: OpenDSM daily backend with a second scoped compatibility step

`opendsm_daily` fits the OpenDSM daily model in the isolated worker, as the owner asked
(OpenDSM for hourly, daily and monthly analysis). Hourly series are summed to complete
local days in the main process; a day with a missing, invalid or held-out hour stays
missing. Under the pinned numpy 2.5.4 the daily model fails inside its split test,
because numpy 2 returns real eigen results as complex arrays. A version-guarded step,
modelled on the existing hourly fix, returns the real parts only when every imaginary
part is exactly zero, and records each call in the model payload; it is stated in
[OpenDSM compatibility](opendsm_compatibility.md) for the owner to confirm. Acceptance
policies keep their three CV(RMSE) limits and need a fourth only to assess a daily run.

## 2026-11-15: one method registry with roles

`common/solvers.py` now declares every calculation method once: the four forward
families, `Energy_carriers` (conversion), the three inverse backends and four planned
methods (TOWT, daily change point, signature and sampled calibration), each with its
role, resolution, inputs, products, runtime and status. The forward catalogue, its
names and order are unchanged; the inverse `BACKENDS` set is derived from the registry
and the inverse workflow dispatches through a small backend table. `dt-methods` prints
the registry and writes [method registry](method_registry.md). Results are unchanged:
the five-building runs and the 5P inverse example reproduce exactly.

## 2026-11-15: native ISO 7730 kernel, library only as an offline oracle

PMV and PPD are computed by a native, numpy-only ISO 7730 kernel, as the owner chose on
14 November. `pythermalcomfort` 4.8.1 (which needs scipy and numba) runs only in a
throw-away environment that writes `tests/fixtures/pmv_reference.csv`; the kernel agrees
within 0.003 PMV and 0.15 PPD. Hours with inputs outside the ISO ranges are not
evaluated and lower the coverage. Comfort KPIs read simulated series from Dynamic_RC
runs and measured series from a sensor registry; ambiguous local times at clock changes
are refused rather than guessed. The air-speed setting is the ISO relative air speed and
clothing is not adjusted for activity; both are stated for confirmation.

## 2026-11-15: KPI input workbook with one sheet per CSV contract

People enter recorded KPIs, targets, reference areas, scenarios, sensor and meter
registries and comfort assumptions in `data/examples/KPI_inputs.xlsx`. Each sheet has
the CSV column names in row 1, so a sheet is one web data table; `dt-kpi-inputs`
compiles the workbook to the CSV contracts and checks them with the readers `dt-kpi`
uses. Only literal values are accepted. The reference areas are an override that must
agree with `building_facts.csv`. openpyxl remains an optional extra (`kpi-inputs`).

## 2026-11-15: paired savings, recorded values, targets, E12 and compliance levels

The KPI layer now compares paired runs (savings as baseline − alternative, with the
support checks of `postprocess_energy.py`), passes recorded values through, joins
editable targets (`configs/targets_spheere.csv`) and computes E12 by both methods the
owner asked for. The EN ISO 52000-1 ratio is computed without crediting exports
(`k_exp = 0`); other values are refused until the standard's export treatment is
confirmed. nZEB and ZEmB are derived variants of E1 and C1, as the SPHEERE comparison
workbook proposes; their national thresholds are entered as targets and are not in the
defaults. See [KPI layer](kpi_layer.md).

## 2026-11-15: catalogue-driven KPI layer

KPIs are computed by `dt-kpi` from completed exports, outside the solvers. The
catalogue `configs/kpi_catalogue.csv` holds one row per KPI and variant for all 70
catalogue codes; three rules (`intensity`, `ratio`, `scaled`) cover the ten KPIs
activated now. Where the catalogue text allows two numbers, both are given as variants
(imported and net for E13, C1, EC1) or the reading is stated in the row notes for the
owners to confirm (R4 as electricity dependency; E15 as a simulated seasonal ratio, not
EN 14825). Portfolio values are total over total. `scripts/postprocess_energy.py` is
unchanged and reproduced by the new layer. See [KPI layer](kpi_layer.md).

## 2026-11-15: building facts as a separate command

The reference area of every intensity KPI is the net conditioned area, equal to the
gross floor area times the net floor coefficient (owner's decision of 14 November).
`dt-building-facts` exports it with the envelope U-values and conductance as a separate
command, so existing energy-run inventories and reuse hashes are unchanged. Values come
from the preprocessed inputs the solvers use: the floor U includes the 0.7 ground factor,
and adiabatic surfaces are excluded. For tabular input the coefficient is derived.
See [building facts](building_facts.md).

## 2026-11-15: exact run comparison as the safety net for v0.7.0

Before the v0.7.0 work packages, the five-building all-engine and Monthly_SS runs were
recorded in [reports/wp0_baseline_20261115](../reports/wp0_baseline_20261115/README.md)
and shown to be deterministic. `scripts/compare_runs.py` compares two run folders table
by table, in file order and with zero tolerance by default; identifiers are compared as
text. It is the check for every later change declared to leave results unchanged.
`scripts/verify_reproduction.py` remains the tool for reviewed historical comparisons
across renamed folders.

## 2026-11-14: BESTEST comparison through equivalent inputs, no solver change

The thirteen ASHRAE 140-2007 cases requested for Dynamic_RC (5R1C and 7R2C) are run
through the existing inputs. The owner asked that the implementation stay unchanged
and that the window-to-wall ratio be computed to match each case. Section 5.1.5 of
the Standard permits equivalent inputs with a stated basis, applied to all cases.

Two input sets were fixed before any case was run. S0 contains only what is needed
to run: one window-to-wall ratio (12/75.6) with all external wall area assigned to
the window orientation, the Standard's altitude-adjusted air flows, an adiabatic
floor, a fully convective system template, and a second pass for initialisation.
S1 adds equivalences taken from tables of the Standard: glazing angular dependence
as seasonal window coefficients, an equivalent wall absorptance, and insulation
thickness matching the Standard's air-to-air resistance. Both are reported.

Results are classified, not gated; `data/bestest/expected_results.csv` is a
regression record in which an out-of-range value is a finding. The weather file of
the Standard is referenced by path and hash and is not stored in the repository.
Observations about the solvers (default ideal load 65 % convective, 5R1C capacity in
heavy constructions, ground-floor boundary, single window-to-wall ratio) are listed
in the [BESTEST report](bestest_validation.md) for a later decision; none was acted on.

## 2026-10-10: shared energy workbook and contract completion

The current distribution has four thermal families and one optional downstream
energy layer. Three formula workbooks now expose monthly system/carrier,
renewable/meter and impact calculations. Existing simplified/VB thermal sheets
are preserved; QSS has a direct balance companion. Weather-derived production
and ancillary loads are explicit preprocessing inputs, not inferred from monthly
thermal demand. Frozen Python values feed terminal audits only. Native Excel
checks include all reported VB modes and meaningful input perturbations.
See [workbook instructions](<workbook_instructions.md>) and
[validation evidence](<../reports/workbooks/workbook_validation.md>).
The earlier dated decisions below describe their historical version.

## 2026-09-17: consolidation without changing scientific assumptions

1. One installed package and a single versioned input manifest originally served three independent launchers; Monthly_SS_VBDD later became the fourth. Separate physical solvers remain separate.
2. Case display names become Test building 1–5, in the requested order. IDs 1,18,19,20,21 are unchanged; they also influence deterministic stochastic-system inputs. Physical inputs and geometry remain unchanged.
3. The primary comparison remains useful sensible zone plus AHU demand, in positive kWh. Candidate-minus-reference differences use the reference denominator. Legacy Model 3 has a different AHU boundary and remains explicitly NOT_COMPARABLE for strict totals.
4. Independent lower/upper zones are retained, with no new inter-zone heat transfer. The collapsed alternative maps complete two-zone inputs into one equivalent case; it is not the removal of a zone. A native single-zone input needs no second-zone placeholders.
5. Retain the current 0.7-U ground treatment, solar transposition, gains, mass-class mapping, airflow averaging, seasons, initial state and emitter/system behaviour. No tuning or new scientific defaults were introduced to improve agreement.
6. Prepare simplified mapped inputs directly from common preprocessed inputs. Verify those intermediate values against the old monthly-output mapping; do not require a monthly heat-demand solve in simplified production runs.
7. Archive old completed runs and source copies. Reissue current reports with new labels. Do not rewrite golden Model 3 CSVs or historical manifests.
8. Remove obsolete project branding from active code, examples and user documentation. Preserve required copyright and licence attribution in the notices. Historical archive contents retain their original provenance.

## Retained scientific boundaries

The example uses the received Venice EPW, synthetic 2023 calendar and unchanged weather/solar conventions. Test building 5 has 36 m total height and 12 floors. Older results for a different geometry are not a benchmark for this case.

Exact standard edition/clause coverage, alternative ground methods, AHU availability semantics, production meter boundaries and carrier allocation, calibration/validation periods, environmental-factor geography/year, warm-up strategy and zone coupling remain open. The refactor does not select new values for them. No compliance, calibration or empirical-validation claim follows from preserved results.

The original integration decisions for 5P fitting, coefficient interpretation and mapping are retained in [integration decisions](<integration_decisions.md>), with current terminology.

## 2026-09-17: embed the complete Model 3 pipeline in integration

The separate active `third_party/model3_legacy` location was confusing because
Model 3 is required by simplified simulations. The complete pipeline now lives
in `src/dt_prototype/Monthly_SS_simplified/model3/`, beside its adapter, mapping and
comparison workflow. `Model3Engine` imports that module directly.

The calculation source, example CSVs and golden reference CSVs were moved
without byte changes. Documentation and small command wrappers were adjusted
only so the pipeline runs as an installed subpackage. The former folder is
preserved in the user's pre-cleanup backup.

The source hash remains
`d0d4add1770f3e21cb9ae178f4ce8d206554a2ec9da1b63c8e50b55373e26f9c`.
Both simplified zone representations and all detailed five-building comparison
rows reproduce the previous numerical results exactly. The embedded Model 3
golden outputs and current regression suite retain this check; the dated
relocation artifact remains in the user's backup.

## 2026-09-17: unified launchers and tabular geometry

The three thin run scripts are grouped in `runners/` and have explicit engine
names. They remain independent selectors of the dynamic, monthly and Model 3
engines; grouping the wrappers does not merge their heat-balance equations.

The common geometry input now accepts either footprint-based GeoJSON or three
normalized CSV tables. The CSV contract records the simulation-ready building,
zone and surface values derived from GeoJSON. This avoids automatic polygon
extraction for direct tabular studies while retaining the GeoJSON route. Exact
geometry reconstruction and numerical output parity are protected by tests.
