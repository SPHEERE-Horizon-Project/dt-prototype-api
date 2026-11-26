# Critical architecture, documentation and testing review — 11 November 2026

The existing separation of thermal solvers, shared energy accounting and inverse
analysis is a sound basis for further development. Preserve it. The largest
immediate improvements are clearer capability boundaries, discoverable workflow
documentation and fewer repeated calculations, rather than a new framework.

This is a targeted architectural and execution review of the supplied source
folder, supported by tests and before/after runs. It is not an exhaustive
line-by-line scientific audit. The folder has no Git metadata; the supplied
publication manifest remains the original source record.

## Findings and decisions

| Priority | Finding and evidence | Decision / next action |
|---|---|---|
| High | A common physical input route exists, but inverse models consume observations, weather and meter identities (`common/project.py`, `Inverse_models/data.py`) | Preserve two typed contracts with shared identity/provenance conventions; do not require geometry for inverse-only work |
| High | Parametric rows, inverse analysis and measured acceptance exist; automatic sampling and physical parameter calibration do not (`study.py`, `Inverse_models/workflow.py`, `acceptance.py`) | Document current and proposed paths separately; add a small sampling/calibration driver only against an agreed experiment |
| High | The suite is broad, but regression, shared-input parity and synthetic fitting answer different questions | Add an evidence taxonomy and case rationale; prioritise a measured pilot for claims about building accuracy |
| Medium | VBDD repeatedly converts the annual calendar per zone/month; shared energy recomputes monthly outputs and identical no-solar inputs | Reuse calendar masks and local aggregation results without changing numerical reduction order; retain validation |
| Medium | Forward dispatch/capability knowledge appears in several CLI/orchestration/validation sites; the monthly abstract engine is local | Inventory and consolidate a static capability table when adding the next solver; no plugin framework now |
| Medium | Mapping and execution functions combine several responsibilities: `write_reference_case_as_model3_inputs` is 483 lines; dynamic `run_building` is 294 | Extract unit/physical mapping, numerical execution and reporting in separately verified steps when these functions change; avoid wholesale rewrites |
| Medium | `Energy_carriers/workflow.py` produces comparison sensitivities even for a selected engine | Profile production use; consider an explicit optional diagnostics policy with manifest/report compatibility |
| Medium | Failure granularity differs among thermal CLI, energy workflow, study jobs and inverse backends | Document it; design portfolio retry semantics before parallel execution |
| Medium | Native dynamic portfolio peak TOTAL sums individual peaks (`Dynamic_RC/postprocessing/kpi.py`) | Clarify non-coincident meaning now; implement a separately named coincident KPI only from aligned intervals |
| Low | Some guidance is stale: resumability described as future; a historical release script described as present | Correct those statements and link each topic to one owner |

The function lengths identify maintainability review targets, not measured
performance bottlenecks. Preprocessing repetition, mutable zone state, hashing
and output generation need profiling before a cache or concurrency design.

## Changes made

- Reworked [architecture](architecture.md) into a high-level software map with
  solver purposes, interfaces, execution layers and failure boundaries.
- Added [five workflow diagrams](workflows.md): geometry to simulation,
  sequential studies, inverse analysis, proposed calibration, and stock-input
  preparation. Architecture and KPI design add two further Mermaid diagrams.
- Added [case-study and test rationale](case_studies_and_tests.md), including
  the original five buildings, shape/zoning studies, inverse tests and evidence
  gaps. Historical expected values remain intact.
- Added [extension and KPI guidance](extensions_and_kpis.md), covering adapter
  responsibilities, existing exports, criteria/versioning, aggregation rules,
  a minimal script layout and input-preparation helpers.
- Improved comments at thermal/service, workflow/failure and native-KPI
  boundaries. The comments explain units, assumptions and extension limits.
- Prepared VBDD calendar-month masks once per building, reusing them across
  zones without changing physical arrays or numerical reduction order.
- Clarified interval aggregation and selected its service columns once, including
  optional moisture. Per-month summation and both validation boundaries remain.
- Reused each case's monthly result table, and aggregated no-solar inputs once
  across the two conversion sensitivity scenarios.
- Added three analytical/metamorphic aggregation tests. No thermal equations,
  fitted-model equations, default settings, input datasets, dependency lists or
  golden values were changed.

No automatic calibration, sampler, general KPI engine, new solver or persistent
cache was added. Those additions need scientific/project choices; their clean
integration points are now documented rather than encoded as arbitrary defaults.

## Verification and limits

The compact [review evidence](../reports/architecture_review_20261111/validation.json)
records actual environment versions, test counts, comparison results and changed
runtime-file hashes. Detailed local runs remain under `outputs/review/`.
The latest recorded outcome is also linked from [validation status](validation_status.md).

The final main suite passed **746 tests plus three subtests** (749 JUnit records),
with five OpenDSM tests deselected. The focused energy/VBDD suite passed 52 tests.
All **320 CSV tables matched exactly**, with maximum numeric difference zero
and unchanged categories/inventory. The independent simplified-model check passed.

Verification uses a fresh pre-change all-engine run from this supplied source
and a post-change run with the same original five-building inputs. This avoids
confusing the optimisation check with older known historical differences.
`scripts/verify_reproduction.py --allow-code-changes` discloses code drift while
still checking the complete CSV inventory, schema, identities, missingness,
numeric tolerances and selected manifest contracts. Its tolerance remains
`1e-6 + 1e-9 * abs(reference)`; categories are exact.

The main suite is run before and after the change, including moisture and shape
cases and standalone calculator tests. The preserved independent simplified
model check is also run. The available OpenDSM worker points to a missing base
Python executable; its five marked tests are explicitly excluded, not claimed
as passing. The main interpreter's versions differ from the original package
lock and are recorded without changing that lock.

The initial test attempt encountered a system temporary-directory permission
error. A fresh workspace test directory resolved it; the initial error log is
retained locally. That failure was not treated as a software baseline.

The VBDD preparation microbenchmark uses all five supplied buildings at hourly
and quarter-hour resolution, with five old/new repetitions in alternating order
and exact prepared-output comparisons. It measures preparation only, not total
portfolio throughput. A separate aggregation check includes validation and
seeded interval energy. The complete output comparison, not a timing improvement,
is the preservation criterion.

| VBDD preparation, five buildings / nine zones | Before, median seconds | After, median seconds | Speedup |
|---|---|---|---|
| Hourly annual inputs | 0.2863 | 0.1696 | 1.69x |
| Quarter-hour annual inputs | 0.9389 | 0.3460 | 2.71x |

These timings exclude shared district preprocessing, thermal solving, conversion
and reporting. Prepared VBDD records match exactly at both resolutions. The
full-suite wall times are not used as a performance comparison because other
verification jobs ran concurrently during parts of those executions.

The review rejected a grouped-summation rewrite: floating-point reduction order
changed a largest-difference-month label when the underlying differences were
near roundoff. Retaining the original reduction order protects both values and
categorical reports; the retained optimisations remove repeated work instead.

Monthly workbooks were not edited or recalculated. The original package and
workbook validation records remain historical records; this review does not
relabel them as validation of the revised code.

## Suggested development sequence

1. **Choose one measured building and meter boundary.** Freeze its data-cleaning,
   weather/operation and holdout policy. Run the existing forward and inverse
   workflows on comparable quantities before adding an optimiser.
2. **Implement one downstream KPI script.** Annual grid-import intensity and
   paired scenario savings are a small useful starting point. Supply the floor
   area definition, eligible periods and scenario pairs as explicit criteria.
3. **Add an external sampler if uncertainty is needed.** Write the existing study
   CSV and preserve correlations, constraints, seeds and failed-sample coverage.
4. **Profile a representative portfolio.** Separate preprocessing, solve,
   conversion, diagnostics and writing. Decide whether local reuse, optional
   diagnostics, batching or parallel workers addresses the measured cost.
5. **Add a solver or calibration driver against these contracts.** Consolidate
   duplicated selection knowledge at that point, with compatibility tests and
   measured/synthetic evidence appropriate to the new method.

This order keeps the core small while making the next scientific choices
explicit and reviewable.
