# Release 0.7.0 (15 November 2026)

Version 0.7.0 adds a KPI layer, measured-data workflows, calibration, one-file recipes and a
project workbook around the solvers, and corrects **one calculation: the 5R1C heat
capacity** (below). Every other calculation of 0.6.0 is unchanged: all Dynamic_RC 7R2C
tables of the example project equal the WP0 baseline byte for byte. Because the capacity
feeds Dynamic_RC 5R1C and every monthly solver, a new workbook edition (v0.7.0) was built
and verified, and the BESTEST record was regenerated. Work packages, decisions and
evidence: [validation status](validation_status.md), [decision log](decision_log.md),
`reports/wp*_20261115/`.

## Calculation change: 5R1C heat capacity (WP17b)

Checked against UNI EN ISO 13786:2008 and 13790:2008 (WP17a) and corrected on the owner's
decision. C_m = Σ κ_j A_j and A_m = C_m² / Σ A_j κ_j² (ISO 13790 Eq. 65, 66) now use the ISO
13786 κ at 24 h **without surface resistances** (ISO 13790 G.7; the network models the
surface layer as H_tr,ms) and **both faces of slabs inside a zone** (ISO 13786 Annex A; in
0.6.0 the ceiling face counted twice and the floor face never). Applies to Dynamic_RC 5R1C,
Monthly_SS, Monthly_SS_simplified and Monthly_SS_VBDD (except its fixed utilisation factor);
7R2C is unchanged. There is no setting for the 0.6.0 method.

| Effect | 0.6.0 | 0.7.0 |
|---|---|---|
| BESTEST case 900 capacity | 7.7 MJ/K | 12.5 MJ/K (7R2C 14.5) |
| BESTEST S1, 5R1C, high-mass outputs within / borderline / outside, 1 step per hour | 15 / 1 / 6 | 21 / 1 / 0 |
| BESTEST S1, 5R1C, low-mass outputs | 18 / 4 / 0 | 17 / 5 / 0 (640 peak cooling 0.3 % below its range) |
| Five example buildings, annual heating per building | — | −0.2 to −5.5 % (Dynamic_RC 5R1C and monthly solvers) |
| Five example buildings, annual cooling per building | — | Dynamic_RC 5R1C −8.1 to −20.4 %; monthly solvers −6.4 to −50.5 % (largest where cooling is small) |

Evidence: [WP17b](../reports/wp17b_5r1c_capacity_20261115/README.md). Results of 0.7.0
before this correction, recorded in the WP15 evidence of the same day, are superseded.
Also changed: the signature calibration uses a 0.1 °C change-point grid (it was 0.5 °C;
with the corrected capacity the coarser grid could not tell set points 0.5 °C apart).

## New commands

| Command | Purpose | Page |
|---|---|---|
| `dt-building-facts` | Reference areas, U-values and envelope conductance per building | [building facts](building_facts.md) |
| `dt-kpi`, `dt-kpi-inputs` | Catalogue-driven KPIs; KPI input workbook | [KPI layer](kpi_layer.md) |
| `dt-methods` | Registry of forward and inverse methods | [method registry](method_registry.md) |
| `dt-recipe` | Facts, weather, energy, pipeline, inverse, calibrate, align and KPI stages from one file | [recipes](recipes.md) |
| `dt-weather-from-measured` | Station CSV → EPW, Erbs split, solar timing diagnostic | [measured weather](measured_weather.md) |
| `dt-align` | Forward run against meters on the same boundary, month by month | [KPI layer](kpi_layer.md) |
| `dt-calibrate` | Signature-guided or sampled calibration of global inputs with a holdout | [calibration](calibration.md) |
| `dt-project-workbook` | One Excel workbook compiled into the project inputs | [project workbook](project_workbook.md) |

Also new: the inverse backend `opendsm_daily` ([solver selection](solver_selection.md),
[OpenDSM compatibility](opendsm_compatibility.md)), the optional
`dynamic.ideal_load_convective_fraction` (default 0.65, unchanged), the ASHRAE 140
BESTEST comparison of Dynamic_RC ([BESTEST validation](bestest_validation.md)) and the
v0.7.0 workbook edition ([spreadsheets/v0.7.0](../spreadsheets/v0.7.0/README.md)).

## KPI coverage (`configs/kpi_catalogue.csv`, 70 codes, 107 variants)

| Coverage | Codes |
|---|---|
| Calculated (34) | E1–E6, E9, E11–E16, IEQ1, IEQ2, IEQ4, IEQ7, C1–C5, EC1, EC3–EC6, EC8, R1, R2, R4, R5, OR5, CIR1 |
| Recorded values passed through and validated (29) | IEQ5, IEQ6, C6, C7, EC7, R7, OR1–OR4, OR6–OR8, CIR2, CON1–CON6, TF1–TF4, SA1–SA5 |
| Future release (7) | E7, E8 (TOWT), E10 (demand response), IEQ3 (AQI formula not defined in the project documents), EC2 (demand charges), R3 (Monte Carlo disruption), R6 (structural breaks) |

Several calculated codes also have recorded variants. The full list is
`reports/wp15_release_20261115/kpi_coverage.csv`.

## Verification

| Check | Result |
|---|---|
| Main test suite | 1205 passed, 1 skipped (the full BESTEST matrix, run separately) |
| OpenDSM tests with the isolated worker | 9 passed |
| All engines against the WP0 baseline (0.6.0 code) | 140 of 320 tables byte-identical (all of Dynamic_RC 7R2C); the 180 others are those of the 5R1C-based solvers, changed by the capacity correction only (the corrected values equal the WP17a option exactly) |
| BESTEST matrix (`DT_BESTEST_FULL=1`) | 34 passed against the regenerated record (7R2C rows identical to 0.6.0) |
| Workbook edition v0.7.0 | Mapping proof 132,470 cells, 0 mismatches; native Excel 0 formula errors; 83,640 live monthly comparisons, 0 mismatches; all check rows PASS; 188,294 formulas unchanged |

Evidence: `reports/wp17b_5r1c_capacity_20261115/` (final state) and
`reports/wp15_release_20261115/` (before the capacity correction: 1196 passed, 320 of 320
tables identical to WP0).

## Decisions and readings for the owner

Each is recorded in its work-package evidence; items 1 to 7 change no 0.6.0 result.

1. Savings uncertainty: the t convention (default two-sided; the Guideline 14 annex example
   uses t(1 − α/4)).
2. Erbs split with a solar constant of 1367 W/m²; for global-only files the timing
   recommendation uses the centroid of global irradiance.
3. Meter months follow the meter clock; bills crossing a month are refused.
4. C5 counts imported carriers at the run's own carbon factors; E4 against meters uses p = 1.
5. Calibration step rule and acceptance limits written in the calibration file.
6. TM52 from the published CIBSE text; building value = worst zone; R2 = share of occupied
   hours inside EN 16798-1 category II.
7. Ideal-load default 0.65 or 1.0 (1.0 lowers annual loads 2–12 % and peaks 10–28 % on the
   examples).
8. **5R1C heat capacity: decided and done (WP17b).** Without surface resistances and with
   both faces of internal slabs, as the default and only method (above).

The former item 5 (inverse KPIs labelled `measured` even for simulated series) was done
on 16 November 2026 (below).

## Amendments of 16 November 2026

Made before the upload, after a review of the release; no calculation changed (all
engines on the example project: 320 of 320 tables byte-identical before and after).
Tests that need the BESTEST weather file are now selected by marker instead of skipped,
so the CI job and every recorded run have zero skips (selections in
[sequential validation](sequential_validation.md)). The calibration methods are
`implemented` in the [method registry](method_registry.md). Inverse and M&V KPI rows
take `basis` from the source type of their series ([KPI layer](kpi_layer.md)); the
recipe example now says `simulated` for its 30 inverse rows. The release procedure in
[release/CI](release_and_ci.md) uses only tools in this repository, and the package
record of 11 November 2026 moved to `reports/package_20261111/`. Test counts: main suite
without the weather file 1196 passed, with it 1210 passed, full BESTEST matrix 1 passed,
OpenDSM 9 passed, all with zero skips. Evidence:
[reports/review_amendments_20261116](../reports/review_amendments_20261116/README.md).

## Amendment of 20 November 2026: TOWT and daily change point replaced by OpenDSM

The OpenDSM hourly and daily baselines replace a classical TOWT implementation: `towt` is
now `superseded` in the [method registry](method_registry.md) rather than planned, and the
notes of E7, E8 and E10 point to OpenDSM. The native daily change-point model `cp_daily` is
likewise `superseded` by `opendsm_daily`. No calculation changed
([decision log](decision_log.md)).

## Not in this release

Loops, parallel stages and resume in recipes; hourly meter alignment; AQI; TOWT models (superseded by OpenDSM, see the amendment above);
crediting exported energy in E12 (needs the ISO 52000-1 export rule); the online
`pythermalcomfort` table (needs the owner's agreement to download).
