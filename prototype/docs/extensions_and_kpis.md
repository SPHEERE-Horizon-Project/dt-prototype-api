# Lean extensions, exports and custom KPIs

Keep numerical kernels, input adapters, orchestration and project criteria
separate. The [software map](architecture.md) identifies existing interfaces;
[workflows](workflows.md) distinguishes implemented operations from future work.
Everything labelled proposed below is a design recommendation, not a new API.
The [12 November implementation](reusable_tools.md) now provides the static
forward catalogue, optional diagnostics, paired sampling, initial energy KPIs
and coincident peak helper. The broader recommendations below remain design
guidance; arbitrary KPI formula engines and physical calibration are not added.

## Adding a forward or inverse solver

For a forward solver, implement a small component that accepts prepared physical
data and owns only its numerical method. Add an explicit adapter in
`Energy_carriers/adapters.py` returning `ThermalCase` with aligned time axes,
positive service kWh and a distinct model/representation identity. Reuse shared
energy conversion. A solver with a different service boundary must declare it,
not disguise it under an existing name.

Current dispatch is explicit rather than plugin discovery. `common/solvers.py`
now owns names, networks, resolution/collapse capabilities and comparison order.
The CLI, pipeline, study and schema generator consume it. A new family still
needs option/adapter implementation and tests; registration alone cannot supply
its physics. Avoid a dynamic plugin framework or scheduler just to replace branches.

For an inverse backend, preserve the `Dataset` observation/clock/identity
contract. Extend the backend catalogue, option validation, fit/predict/evaluate
dispatch, saved-artifact validation and reporting. Test that prediction never
refits, holdout targets cannot influence training, and loaded artifacts reject
incompatible meters. Use the isolated worker pattern only when dependencies
require it. The 5P kernel currently lives under `Monthly_SS_simplified`; moving
it would need compatibility imports and unchanged saved-fit behaviour, not a
second copy of the fitter.

Contract tests for either extension should cover units/signs, temporal support,
empty/invalid input, identity and failure status. Add a scientifically meaningful
analytic or synthetic case and a real adapter integration check. Document the
approximation and supported operating envelope beside the kernel.

## Use existing exports first

| Analysis target | Existing export | Selection needed |
|---|---|---|
| Useful heating/cooling | Thermal `monthly.csv`, or shared `thermal_zone_monthly.csv` | Building, model, representation, service, period |
| Service efficiency | `service_monthly.csv` / `service_annual.csv` | Technology, carrier and service; compute output/input ratio |
| Imported energy and operational impact | `energy_monthly.csv` / `energy_annual.csv` | One model/representation per scenario, explicit meter quantity |
| Coincident profiles or peaks | Dynamic case `energy_intervals.csv.gz` or native thermal power output | Genuine aligned intervals and matching boundaries |
| Parametric comparisons | Study `monthly.csv` / `annual.csv` | `study_run_id`, scenario/sample metadata and model identity |
| Statistical prediction / M&V | `predictions.csv`, `monthly_predictions.csv`, `comparison_metrics.csv` | Series/model/split, eligible common support and qualification |
| LCC/LCA/MCI | Assessment and standalone exports | Asset scope, study/price basis, time horizon and units |

Use manifests and indexes to locate cases; do not guess hashed case filenames.
Read IDs as strings (including leading zeros). Check completion at the correct
level: job, building or inverse series/backend. Preserve partial coverage instead
of silently presenting the surviving rows as a complete stock.

CSV/JSON already cover most custom processing. Keep wide solver-native exports
for compatibility and add a thin downstream normalisation step only when needed.
Parquet can be an optional export for demonstrated large-data needs; it should
not become a mandatory numerical dependency just for a new KPI.

## Proposed minimal KPI implementation pattern

*Implemented in 0.7.0 as the catalogue-driven KPI layer: see [KPI layer](kpi_layer.md).
The text below records the original design guidance.*

Begin with one `scripts/postprocess_<purpose>.py` containing a small CLI and pure
functions. Inputs are explicit export paths plus a versioned criteria JSON.
Outputs go to a new directory. Once two independent scripts share a meaningful
operation, extract that function into `src/dt_prototype/postprocessing/`.
Do not add project criteria to thermal models or make a universal expression
language before there is a concrete requirement.

The data flow is:

```mermaid
flowchart LR
    RUN[Completed exports and manifest] --> CHECK[Validate selection, units and support]
    CRIT[Versioned KPI criteria and denominators] --> CHECK
    CHECK --> SELECT[Exactly one model and representation per comparison]
    SELECT --> FUNC[Pure KPI functions]
    FUNC --> TAB[kpis.csv]
    FUNC --> META[Criteria, hashes, coverage and warnings]
```

A proposed result row contains `source_run_id`, `building_id`, `scenario_id`,
`sample_id` where applicable, `model`, `representation`, `period`, `boundary_id`,
`kpi_id`, `value`, `unit`, `coverage` and `status`. These are proposed downstream
fields; current exports use their documented component-specific column names.

Record source file hashes, the selected rows/method, criteria version/hash,
script version, numerator/denominator definitions and missing-data policy in
`postprocessing.json`. Keep numerical functions independent of file writing so
they are easy to test with hand-calculated examples.

| KPI | Explicit definition | Common error to prevent |
|---|---|---|
| Energy intensity | Selected annual kWh / reviewed conditioned net floor area | Mixing gross/net area; averaging building ratios instead of total energy / total area |
| Seasonal performance | Sum of generator output / sum of delivered input on identical support | Averaging monthly COP values |
| Portfolio peak | Maximum of aligned summed interval powers | Summing individual peak values, or inventing peaks from monthly totals |
| PV self-consumption | Self-consumed generation / total generation | Confusing self-consumption with load coverage; zero generation needs an undefined status |
| Scenario savings | Paired baseline minus alternative at the same boundary/support | Adding alternative models or mixing sampled populations |
| M&V savings | Frozen-baseline counterfactual minus observed reporting energy | Using training residuals as savings, sign reversal or assuming uncertainty terms are independent |
| Whole-life impact | Explicit operational horizon plus compatible asset scope | Adding annual energy/carbon to undiscounted lifetime totals without a declared basis |

Inverse reports use `residual = observed - predicted`. Counterfactual savings
use `predicted baseline - observed reporting energy`, so their sign is opposite
on matching observations. Do not relabel the residual column as savings.

For a concrete first script, choose annual grid-import intensity and paired
scenario savings: both use existing exports and transparent denominators.
Keep comfort/peak KPIs in a second script requiring dynamic time series. No
arbitrary comfort thresholds, discount rates or normalisation policy are chosen
by this review; those are project criteria to supply when implementing it.

Native `Dynamic_RC/postprocessing/kpi.py` remains the owner of native dynamic
KPIs. Its portfolio TOTAL peak fields currently sum individual peaks, so they
are **non-coincident** totals. Existing names/values are retained for compatibility;
a new coincident peak KPI must be separately named and tested.

## Computation and maintainability priorities

1. Keep validation at input/result boundaries. Reuse completed energy runs through
   the existing compatibility checks for changed downstream analysis.
2. Remove repeated work inside a run before adding caches. This review prepares
   VBDD calendar masks once per building for all zones, reuses a result's monthly
   table, and aggregates no-solar inputs once across conversion scenarios.
   Monthly sums retain their reduction order to preserve diagnostic rankings.
3. Profile remaining repeated `build_zone`, preflight/preprocessing, geometry
   loading, hashing and reporting on real workloads. A monthly solver can still
   require hourly weather/schedule preparation; bypassing it changes semantics.
4. The explicit `full`/`core` diagnostics policy now lets repeated studies omit
   extra sensitivity runs and figures. Benchmark the actual workload; `full`
   remains the default and `core` records intentional omissions in its report.
5. If shared prepared data becomes necessary, keep it immutable within a run.
   A persistent cache must include inputs, code/schema, calendar, resolution,
   shading and settings; mutable building/zone state must not leak across runs.

Use code comments for physical units, sign conventions, averaging assumptions,
state mutation and failure boundaries. Avoid line-by-line narration, historical
task IDs without a reference, and docstrings that promise unsupported workflows.
Expand dense statements when touching the function for a substantive change;
avoid repository-wide formatting churn that obscures numerical review.

Keep one documentation owner per concern: architecture, workflow diagrams,
contracts, solver methods, test rationale, execution instructions and dated
evidence. Cross-link these pages. Historical review counts remain historical;
new code or new output baselines require fresh evidence, not relabelled old files.
