# Why these cases exist, and what the tests establish

Use [architecture](architecture.md) to locate code and [workflows](workflows.md)
to choose an experiment. This page owns the rationale, not a second list of test
counts or commands. [Validation status](validation_status.md) owns dated results;
[sequential validation](sequential_validation.md) owns how to run the checks.

## Different questions require different evidence

| Evidence | Question answered | Does not establish |
|---|---|---|
| Analytical / limiting case | Does the implementation conserve energy or recover a known solution? | Accuracy of all physical approximations |
| Golden regression | Did a selected output change? | Whether the historical value is physically correct |
| GeoJSON/table parity | Do two input routes represent the same model? | Agreement of different solvers |
| Cross-model comparison | How do approximations change results under controlled inputs? | Which model is closest to a real building |
| Synthetic inverse recovery | Can fitting/reloading recover a designed statistical relationship without leakage? | Field M&V performance |
| Measured holdout evaluation | Does a frozen model predict eligible unseen observations at the chosen boundary? | Universal accuracy, unique physical parameters or regulatory compliance |
| Runtime / scaling benchmark | What costs time or memory for this workload? | Accuracy, or performance on another stock/platform |

No single pass count replaces this distinction. Keep measured validation separate
from comparisons in which both methods derive inputs from the same code.

## The original five buildings

The source is `data/examples/example_district.geojson`. This is a heterogeneous
regression portfolio, not a representative statistical sample of a building stock.
All five share the example envelope-vintage assignment and supplied climate;
do not infer broad climate/material coverage from five building names.

| Display name / ID | Features exercised | Reason to retain it |
|---|---|---|
| Test building 1 / `1` | Four floors, food lower zone and services above, geometry correction factors | Mixed schedules, legacy two-zone assembly, AHU and zone aggregation |
| Test building 2 / `18` | Three floors, food/residential uses, PV and solar-thermal flags | Mixed use, system assignments and renewable-path integration |
| Test building 3 / `19` | Four floors, food/residential uses, heat-pump assignment | Geometry/volume corrections and a contrasting system route |
| Test building 4 / `20` | Eight floors, residential/services uses, multipolygon and courtyard | Polygon holes, multiple footprint parts and mixed-use geometry |
| Test building 5 / `21` | Twelve floors, services, empty lower-use field, two holes | Legacy single-zone path, larger extensive quantities and holes |

Geometry flags and native system assignments are not the authoritative shared
energy specification: `configs/energy_example.json` supplies explicit technology,
renewable and carrier settings for that route. Preserve this distinction when
designing a new experiment.

`tests/Monthly_SS/test_five_case_regression.py` checks annual sensible totals
against a retained reference. Shared-energy tests separately check service
conversion, zoning and renewable balances. These should stay separate: changing
a tariff must not require changing a thermal regression value.

## Purpose of the other case families

| Case family | Primary evidence in the repository | Expected result / interpretation |
|---|---|---|
| Constant-weather boxes and RC networks | `tests/Dynamic_RC/test_models.py`, `test_zone.py`, `test_runner_postprocessing.py` | Physical response, sign and zone-summing checks; inspect assumptions behind each analytic expectation |
| Geometry and shared inputs | `tests/test_tabular_inputs.py`, `test_shared_inputs.py` | Same prepared input via both routes; simplified/monthly runs must not invoke another forward solve |
| Explicit 1/2/3 floor groups | `tests/test_explicit_zoning.py`, `test_study.py` | Floor/area/volume conservation, interface mass, route parity and sequential behaviour |
| Rectangle/L/H/T/U/courtyard | `tests/test_parametric_shapes.py`, `configs/study_shapes.json` | Geometry, holes and zone/route combinations; 36 configured monthly jobs form 18 route pairs |
| VBDD and monthly limits | `tests/Monthly_SS_VBDD/test_vbdd.py`, `tests/Monthly_SS_simplified/test_limiting_cases.py` | Conditional QSS equivalence and known limits, not universal method equality |
| Shared energy | `tests/Energy_carriers/` | Hand-calculated conversion, PV/ST, carrier balances, nonlinear aggregation and zone allocation |
| Moisture, shading, adiabatic surfaces | `tests/test_moisture.py`, `test_tabular_moisture.py`, `test_shading.py`, `test_adiabatic_boundaries.py` | Feature behaviour and compatibility; not independent urban-solar or coupled-zone validation |
| 5P and inverse lifecycle | `tests/Monthly_SS_simplified/test_five_parameter.py`, `tests/Inverse_models/test_inverse_models.py` | Synthetic fit, split leakage, missingness, clock, identity and frozen-model reload |
| Real OpenDSM | Tests marked `opendsm`, plus compatibility worker checks | Real library behaviour in its isolated environment; unmarked tests cannot substitute for this |
| Study / pipeline / validation | `tests/test_study.py`, `tests/Assessment/test_pipeline.py`, `tests/test_reliability_improvements.py` | Failure states, source snapshots, resume, stage routing and acceptance boundaries |
| Reusable sampling and KPI tools | `tests/test_implementation_tools.py`, `configs/sampling_example.json`, `configs/postprocess_example.json` | Reproducible paired samples, constraints, complete exports, area weighting, negative savings, zero baselines and coincident peaks; full/core physical-result equivalence |
| Asset calculators | `tests/Assessment/`, `standalone/*/tests/` | Units/IDs/quantities and source benchmarks, independent of thermal accuracy |
| Monthly workbooks | `reports/workbooks/workbook_validation.md` | Formula agreement for recorded settings, not general Python feature parity |

## Critical assessment and next tests

The suite already contains useful independent balances and leakage/identity
checks; replacing these with broad snapshot files would weaken it. Many large
integration cases also repeat preprocessing and numerical solves. Keep a fast
set of contract/analytic tests, with the full geometry/moisture/solver matrix for
changes touching shared inputs, thermal algorithms or releases. Do not reduce
the matrix merely to improve the reported duration.

Prioritise the following additions when the corresponding feature is developed:

1. **Measured pilot:** a curated building with known meter boundary, surveyed
   inputs, explicit data cleaning and untouched seasonal holdout. Compare
   physical and statistical models on the same support and report rejected data.
2. **Calibration:** synthetic known-parameter recovery plus deliberately
   non-identifiable examples, bounds, frozen test data and optimiser failure.
3. **Sampling:** the reusable helper now tests seeded reproducibility,
   paired scenarios, rejection constraints and exhausted attempt budgets.
   Correlated distributions, probabilistic summaries, failed-sample coverage
   and quantile convergence need tests when those features are added.
4. **KPI aggregation:** new tests cover buildings peaking at different times,
   differing floor areas, ambiguous model/representation rows, missing intervals,
   negative savings and zero denominators. Apply the same analytical approach
   to each additional project-specific KPI.
5. **Independent physics references:** solar geometry, warm-up sensitivity,
   cooling/AHU decomposition and three-zone moisture. Route parity shares much
   preprocessing and cannot independently validate it.
6. **Stock scaling:** repeatable 10/100/1,000-building workloads, including
   memory and output size, before persistent caching or parallel execution.

For each new test, state the invariant, why the input excites it, and the basis
of its tolerance. Use exact comparison for identity/categories and tolerances
with units for numerical quantities. Do not update golden values until a
documented model/input decision explains the change.

The review adds three aggregation invariants: unequal-duration temperature
weighting with latent energy, rejection of incomplete months, and conservation
under interval subdivision. These protect an efficiency change without using
the new implementation itself as the expected answer.
