# Building digital twin: software map

DT-Prototype is a calculation and analysis core for a building digital twin.
It supports physical simulation, statistical analysis of measured or simulated
energy, and downstream asset assessment. It does not currently provide live
sensor ingestion, a state estimator or a control service. Since 0.7.0 it computes
KPIs, simulates measured weather years, compares runs with meters and calibrates a few
global inputs (see the layers below and [release 0.7.0](release_0_7_0.md)). A twin
application can compose the existing calculations around versioned building data and
observations.

Read this page for structure, [workflows](workflows.md) for the modelling journey,
[case-study rationale](case_studies_and_tests.md) for what the evidence means,
and [extension and KPI design](extensions_and_kpis.md) for future development.
The [critical review](critical_review_20261111.md) records findings and changes.
The [implemented reusable tools](reusable_tools.md) describe the subsequent
solver catalogue, diagnostics policy, sampled studies and KPI commands.
Use [installation](installation.md) and the
[worked walkthrough](parametric_sequential_runs.md) for executable commands.

## Responsibilities and input boundaries

```mermaid
flowchart TD
    G[Projected GeoJSON or geometry tables] --> P[Shared physical preprocessing]
    L[Envelope, schedules, systems, EPW and operation] --> P
    P --> F[Forward solver adapters]
    F --> Q[Useful thermal demand]
    Q --> E[Shared energy conversion and meter accounting]
    E --> R[Versioned exports and manifests]
    Q --> R
    O[Measured energy, weather, identities and quality flags] --> I[Inverse data adapters]
    R -->|Selected simulated target| I
    I --> S[Fit, predict or evaluate statistical model]
    S --> X[Predictions, residuals, metrics and saved model]
    R --> K[Custom post-processing]
    X --> K
    A[Asset quantities and characterisation] --> C[Standalone LCC, LCA, MCI]
    C --> B[Assessment importer]
    E --> B
    B --> K
```

The common approach is **shared identities, units, provenance and explicit
adapters**, not a single table containing every possible input. Geometry and
materials describe a physical system; measured intervals describe observations.
Requiring geometry for meter-only regression would add unnecessary dependencies.
A meter series cannot specify a physical envelope.

| Responsibility | Existing owner | Boundary to preserve |
|---|---|---|
| Physical inputs | `common/project.py`, `common/preprocessing/`, `preparation.py` | Both geometry routes produce the same building/zone/surface objects |
| Component dynamic parameters | `common/wall_dynamics.py`, `common/solar_collector.py` | One ISO 13786 / VDI 6007 chain matrix for 5R1C, Monthly_SS and 7R2C ([methods](wall_dynamic_parameters.md)); one collector equation for native and shared energy paths |
| Thermal calculation | Four forward component folders | Each solver owns its equations and approximations |
| Services/carriers/meters | `Energy_carriers/` | Positive interval energy, explicit efficiencies, renewables and balance checks |
| Statistical modelling | `Inverse_models/` | Interval/weather contract, quality/split policy and saved-model identity |
| Orchestration/reporting | `cli.py`, `pipeline.py`, `study.py`, `recipe.py`, component reporting | Select operations and preserve status/provenance; no new physics or project-specific KPIs |
| KPIs (0.7.0) | `postprocessing/` (catalogue, settings, streams, rules, comfort, inverse and M&V, alignment, overheating), `common/building_facts.py` | Reads completed exports only; KPI definitions are catalogue data; every catalogue row appears once in `coverage.csv` |
| Measured data and calibration (0.7.0) | `common/preprocessing/measured_weather.py`, `postprocessing/alignment.py`, `calibration.py` | Weather becomes an ordinary EPW; meters compared only on the same carrier and boundary; calibration runs existing preparation and forward code and never edits sources |
| Input workbooks (0.7.0) | `project_workbook.py`, `postprocessing/workbook.py` | Compile into the existing JSON/CSV contracts; no second input format downstream |

`Assessment/` and `standalone/` are downstream asset tools. Inventory sizing
factors do not resize thermal plant. The characterisation runner can invoke
standalone calculators; the pipeline Assessment stage imports their results.

## Solvers are approximations, not an accuracy ladder

| Family | Calculation | Reason to choose it | Limitation |
|---|---|---|---|
| Dynamic_RC 5R1C / 7R2C | RC time integration; loads and state temperatures | Dynamics, schedules, controls and peaks | Initial-state sensitivity; independent zones; more states do not establish empirical accuracy |
| Monthly_SS | Monthly semi-stationary sensible balance | Monthly demand and scenario screening | Cannot reconstruct hourly peaks/coincidence |
| Monthly_SS_simplified | Mapped monthly balance, zone sum or building collapse | Reduced representation and aggregation sensitivity | Mapping, mass-class and collapsed-input approximations |
| Monthly_SS_VBDD | Variable-base degree days; direct/temperature-linear solar; monthly/fixed utilisation | Loss/gain moments and response approximations | Direct monthly equivalence to Monthly_SS is conditional; other variants are distinct |
| 5P monthly inverse | Bounded temperature-response regression | Baseload/change points and monthly normalisation | Coverage and identifiability; fitted coefficients are not identified physical components |
| OpenDSM billing / hourly | Statistical baseline and prediction | Billing or genuine hourly analysis | Separate runtime; native qualification and uncertainty limits |

See [solver selection](solver_selection.md) for exact selectors. Shared default
comparisons use ideal emitters and a defined sensible boundary; explicit moisture
mode adds latent services. Native Dynamic_RC plant options are a different
boundary: they can change emitter physics and useful demand.

## Interfaces that already provide modularity

| Interface | Input | Output |
|---|---|---|
| `ProjectInputs.load(...).preprocess()` | Project JSON, geometry, libraries, EPW | Prepared district/buildings/weather |
| `Energy_carriers.adapters.solve_cases(...)` | Prepared building, weather, operating/solver options | `ThermalCase`: name, resolution, representation and zone frames |
| `ThermalCase.total()` | Aligned zone frames | Positive kWh for each service, time and month |
| `energy_inputs(...)`, `calculate(...)` | Thermal case, ancillary/renewable data, energy config | Services/carriers/meters at interval, monthly and annual resolution |
| `Inverse_models.adapters.load_dataset(...)` | Measured CSVs or selected simulation outputs | `Dataset`: observations, weather, series identities, clock and provenance |
| `run_inverse(...)` | Data config, backends and operation | Saved models, predictions, metrics and individual status |

These are internal Python interfaces, not a promised stable plugin API.
`common/solvers.py` owns the static capability catalogue and comparison order;
adding a solver still requires its physical adapter and tests.
`Monthly_SS_simplified/engines/base.py` also defines a monthly
`ForwardPhysicsEngine`; it is not the universal dispatch interface. Avoid a
second universal abstraction until another solver demonstrates a concrete need.

The physical schema still requires `dynamic` and `simplified` settings even for
another family. A future version can separate common physical settings from
selected-solver options, while an adapter continues reading schema 1.0. Do not
silently remove mandatory fields now.

## Execution layers

| Entry point | Responsibility | Boundary |
|---|---|---|
| Individual thermal runners | One thermal family; optional shared energy path | No measured fitting by default |
| `run_Energy_carriers.py` | Physical solve, systems and comparison/sensitivity exports | Inverse meter predictions are not useful-demand inputs |
| `run_Inverse_models.py` | Fit / predict / evaluate selected backends | No geometry requirement or physical parameter tuning |
| `run_Pipeline.py` | New/reused energy, optional inverse analysis/assessment, inverse-only mode | No arbitrary probabilistic/calibration scheduler |
| `run_Prepare.py` | Compact setup to private existing input contracts | No new thermal equations |
| `run_Study.py` | Authored forward CSV rows, sequential execution, verified resume and route pairs | No automatic sampling or inverse job rows |
| `scripts/sample_study.py` | Seeded paired designs compiled into the existing study contract | Independent marginals and explicit inequality constraints; no automatic physical calibration |
| `scripts/postprocess_energy.py` | Explicit annual grid-import intensity and paired scenario savings | Requires complete shared-energy exports and reviewed areas |

`engine=all` is a comparison experiment. The energy runner includes additional
VBDD variants; the thermal study path has its own family/network case list.
Do not assume both enumerate identical cases. Select an explicit engine for
routine production work.
Shared energy `diagnostics=core` omits extra sensitivity calculations and figures
while retaining physical results and checks. `full` preserves historical outputs.

Failure handling differs: the common thermal CLI isolates solver failures per
building; shared energy execution fails a run on an exception; studies isolate
jobs; inverse execution records series/backend failures. Inspect the owning
manifest before treating a portfolio as complete.

## Repository and change boundaries

| Location | Role |
|---|---|
| `configs/`, `data/examples/` | Runnable verification datasets and explicit assumptions |
| `src/dt_prototype/common/` | Shared physical data and validation |
| Solver component folders | Numerical code, adapters and reporting |
| `runners/` | Thin command-line entry points |
| `tests/`, `standalone/*/tests/` | Invariants, regression and integration checks |
| `spreadsheets/` | Monthly formula companions with narrower scope than Python |
| `reports/` | Compact evidence; excluded historical files have an archive index |
| `outputs/` | New runs, generated evidence and custom exports |

Keep the preserved `Monthly_SS_simplified/model3/` kernel and golden outputs
intact until a separately reviewed migration establishes equivalent behaviour.
Native plant conversion and shared energy conversion are also not interchangeable
duplicate implementations. Adiabatic surfaces retain physical inventory and
mass; thermal exposure and roof irradiance for renewables remain separate.

Detailed contracts: [physical data](data_contracts.md), [inverse data](inverse_models.md),
[shared energy](shared_energy_layer.md), [pipeline](pipeline.md),
[asset assessment](assessment_integration.md), [zoning](zone_representation.md)
and [adiabatic boundaries](adiabatic_boundaries.md).
