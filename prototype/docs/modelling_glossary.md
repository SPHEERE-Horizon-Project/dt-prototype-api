# Modelling terms and file roles

Use these definitions across the [walkthrough](<parametric_sequential_runs.md>),
[input contracts](<data_contracts.md>) and [comparison tests](<sequential_validation.md>).

| Term | Meaning in this software |
|---|---|
| Building / `building_id` | Physical building identity, kept stable across scenarios and solver runs; IDs are text |
| Zone | Independently calculated thermal group within a building; explicit vertical grouping supports whole building, ground/upper, or ground/middle/top |
| Zone count / `zone_count` | Geometry choice: how many groups the input contains |
| Representation / `zone_mode` | For simplified/VBDD methods, retain independent-zone sums or calculate a collapsed alternative; it does not select floor grouping |
| Scenario / `scenario_id` | A declared physical/operational alternative such as baseline or retrofit; may be evaluated in several runs |
| Run / job / `run_id` | One executable row in a sequential study; it may contain several buildings and calculation cases |
| Calculation case | One building evaluated with a particular method, representation and resolution; `engine=all` produces several cases per job |
| Study | An ordered collection of jobs with shared definitions, execution status and consolidated results |
| Profile / `profile_id` | Named reusable setup/workflow/solver defaults in the study JSON; nonblank CSV selectors can override them |
| Dataset / `dataset_id` | Named existing geometry source; selecting it replaces the parametric building recipe |
| Parametric preparation | Generate rectangle/L/H/T/U/courtyard geometry and model inputs from a compact building description; it can emit either supported geometry format |
| GeoJSON input | Polygon coordinates and building properties, enabling extrusion and spatial shading preparation |
| Tabular input | Existing `buildings.csv`, `zones.csv`, `surfaces.csv` contract; contains derived thermal geometry rather than original polygon coordinates |
| Library | Versioned background envelope, schedule or system definitions selected by exact keys |
| Setup JSON | High-level single-building/dataset recipe referencing a base project and optionally energy settings |
| Project JSON | Existing shared physical-input configuration: geometry, weather, libraries, calendar and operating/model controls |
| Energy JSON | Shared service technologies, carrier factors, renewable and meter assumptions; required for delivered-energy calculations |
| Pipeline JSON | Existing orchestration of energy and optional assessment/inverse stages; generated forward studies use a subset of its capabilities |
| Study JSON | Profiles, source registries, master CSV path and failure policy for the sequential runner |
| Run CSV | Authored input queue: one row per job, executed in file order |
| `run_log.csv` | Derived execution record with original/effective settings, status, attempt and diagnostics; edit the authored run CSV to change the plan |
| Manifest | Machine-readable execution identity, settings, hashes, states and output associations; not a numerical-results table |
| Preflight | Check input readiness without solving; a passed check does not establish model accuracy or guarantee completion |
| Useful thermal demand | Heating/cooling required at the declared thermal boundary, before technical-system/carrier conversion |
| Delivered carrier energy | Energy attributed to the configured carriers after performance/loss-chain conversion; keep separate from useful demand |
| Physical asset | Assessed construction/equipment group with explicit scope, quantity and units; one asset can serve several energy services |
| Asset quantity mode | `auto` is an estimate times an explicit factor; `direct` uses the supplied final quantity. Neither automatically resizes a thermal model |
| Sample / `sample_id`, `seed` | Provenance for externally generated realizations; these CSV metadata fields do not invoke sampling or override ID-derived DHW seeds |
| Input-route parity | Same method, boundary and inputs through GeoJSON/tabular: identities and numerical results should match |
| Method comparison | Compare different approximations; numerical differences may be legitimate and are not automatically defects |
| Regression | Check established software behaviour against a declared reference/analytical expectation |
| Frozen reference | Immutable evidence for a particular earlier source/input state, not an automatically current validation baseline |

## Select results using the full identity

Use `study_run_id`, `building_id`, `model`, `representation`, `resolution` and
`year`/`period_id`. Alternative methods, source routes and collapsed/native
representations must not be added together as if they were different buildings.

`_kWh` columns are energies, `_W`/power columns are rates, area is m2 and volume
is m3. Useful sensible heating including AHU is `zone_heating_kWh` plus
`ahu_heating_kWh`, with analogous cooling columns. Annual simulation operating
cost/carbon and lifetime asset LCC/LCA totals have different boundaries.

See [numerical results and per-run details — optional archive](validation_archive.md)
and [current capability/evidence status](<validation_status.md>).

## Simplified monthly model name

`Monthly_SS_simplified` is the public name for the simplified monthly
semi-stationary model. It is the model historically called **Model 3**, not an
additional solver family. Select it with `run_Monthly_SS_simplified.py`,
`dt-monthly-ss-simplified`, or `engine=Monthly_SS_simplified`.

`SimplifiedMonthlyEngine` and `SimplifiedMonthlyRequest` are the preferred
Python names. `Model3Engine`, `Model3Request`, the internal `model3` package,
existing output filenames and warning codes remain compatible identifiers.
Historical reports, golden fixtures, source hashes and upstream attribution
retain their original names. The preserved kernel equations are unchanged.
