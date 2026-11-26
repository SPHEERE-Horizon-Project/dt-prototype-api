# Workflows from building inputs to decisions

Solid arrows below describe existing paths. Dashed arrows in the explicitly
labelled future workflow require new orchestration or project-specific scripts.
These diagrams are editable Mermaid source; maintain one source rather than
parallel Mermaid and PlantUML copies. See the [software map](architecture.md).

## 1. One building or a portfolio: physical simulation today

```mermaid
flowchart TD
    GIS[Reviewed projected GeoJSON] --> GE[Geometry loader]
    TABLE[buildings.csv, zones.csv, surfaces.csv] --> GE
    RECIPE[Parametric shape and dimensions] --> PREP[run_Prepare.py]
    PREP --> GIS
    PREP --> TABLE
    GE --> P[Shared preprocessing]
    LIB[Envelope, schedules, systems, EPW and operation] --> P
    P --> B[One or many prepared buildings]
    B --> S{Question and temporal resolution}
    S --> D[Dynamic_RC 5R1C or 7R2C]
    S --> M[Monthly_SS]
    S --> MS[Monthly_SS_simplified]
    S --> V[Monthly_SS_VBDD]
    D --> Q[Useful thermal demand]
    M --> Q
    MS --> Q
    V --> Q
    Q --> T[Thermal-only exports]
    Q --> E[Energy_carriers with energy config]
    E --> O[Services, carriers, meters and impacts]
    T --> K[Custom analysis]
    O --> K
```

The same solver processes one or multiple buildings. A portfolio is not a
coupled district-energy simulation. Zones are independent floor groups;
detailed GeoJSON shading can use spatial context, but there is no general
inter-building or inter-zone heat/airflow exchange.

Start with `configs/example.json` or `configs/example_tabular.json`; use an
individual thermal runner or add `--energy-config configs/energy_example.json`
for shared energy accounting. Use new output directories. Exact commands are
in [running forward and inverse](running_forward_and_inverse.md).

Compare models under fixed weather, schedules, geometry, thermal boundary and
systems. `sum` and `collapsed` are alternative representations, not additive
parts. Spreading a monthly total across hours does not create an hourly model.

## 2. Parametric and sampled studies

```mermaid
flowchart LR
    SET[Setup recipes and reviewed libraries] --> ROW[Explicit run CSV]
    DESIGN[Authored parametric design] --> ROW
    SAMPLE[Externally prepared samples] --> ROW
    SEED[Distributions, constraints, scenarios and seed] --> GEN[sample_study.py]
    GEN --> ROW
    ROW --> STUDY[run_Study.py]
    STUDY --> SNAP[Private inputs and preflight per row]
    SNAP --> RUN[Thermal or energy workflow]
    RUN --> LOG[Job states, fingerprints and outputs]
    LOG --> RESUME[Verified resume]
    RESUME --> STUDY
    LOG --> RESULT[Consolidated monthly and annual CSV]
    RESULT --> POST[Custom scenario or uncertainty analysis]
    LOG --> ENERGY[Selected complete energy exports]
    AREA[Reviewed floor areas and KPI criteria] --> KPI[postprocess_energy.py]
    ENERGY --> KPI
    KPI --> KPIS[Annual import, intensity and paired savings]
```

The runner accepts `scenario_id`, `sample_id` and `seed` as metadata. They do
not sample parameters themselves. The implemented
[`sample_study.py` helper](reusable_tools.md#seeded-paired-studies) writes paired
rows with explicit distributions, constraints, algorithm and seed. Additional
probabilistic summaries and arbitrary correlated designs remain downstream work.

Use `configs/study_quick.json` for the short three-zone GeoJSON/table parity
case, `study_example.json` for solver/zone combinations and `study_shapes.json`
for shapes. `compare_to` tests same-method route equality, not agreement between
different solvers. A row can run many buildings: building ID and study-run ID
are different identities.

For uncertainty work, distinguish scenario choices from random
variability; use paired samples across retrofit scenarios, report failed samples
and coverage, and check quantile convergence. The existing stochastic DHW
facility does not make the whole study a probabilistic framework.

## 3. Measured or simulated data: inverse analysis today

Since 0.7.0 the steps of sections 1, 3 and 4 can be chained in one [recipe](recipes.md):
measured weather → forward run → alignment with the meters → KPIs, or calibration
([calibration](calibration.md), [measured weather](measured_weather.md)).

```mermaid
flowchart TD
    ME[Measured interval energy and weather] --> A[Inverse data adapter]
    SIM[Selected forward thermal or energy exports] --> A
    A --> QC[Identity, clock, coverage, quality and split checks]
    QC --> OP{Operation}
    OP -->|fit| FIT[Fit backends on training data]
    FIT --> SAVE[Saved model and provenance]
    SAVE --> PRED[Predict on compatible inputs]
    OP -->|predict or evaluate| LOAD[Load compatible saved model]
    LOAD --> PRED
    PRED --> OUT[Predictions, residuals, diagnostics and metrics]
    OUT --> ACCEPT[Optional measured holdout acceptance]
    OUT --> POST[Custom M and V analysis]
```

`configs/inverse_5p_example.json` exercises the main-environment path.
`inverse_synthetic_example.json` adds OpenDSM backends and needs the separate
worker. `pipeline_forward_inverse_example.json` runs energy then analyses its
selected outputs. That fit describes a simulation; it is not measured validation.

For M&V, train on eligible pre-intervention data, freeze the baseline, then
predict the counterfactual under reporting-period weather and compatible
features. A downstream script can compare prediction with observed reporting
energy on the same eligible intervals. Document non-routine adjustments and
uncertainty separately. The package provides fit/predict/evaluate and acceptance
checks; it does not supply a complete project M&V protocol or automatically
qualified savings uncertainty.

Compare inverse methods on common monthly observation support, retaining
coverage and qualification. Native billing/hourly scores are not interchangeable.
Do not pass inverse meter predictions through plant/PV conversion again.

This is energy-baseline analysis, not a general time-series forecasting toolkit.
Residual trends, autocorrelation, change detection and additional explanatory
variables belong in explicit downstream diagnostics or a separately tested
backend. Preserve temporal holdouts when evaluating those extensions.

## 4. Normalisation and physical calibration: proposed composition

```mermaid
flowchart TD
    OBS[Measured data and fixed temporal splits] --> BOUND[Common meter, clock and eligible support]
    PHYS[Surveyed building and bounded uncertain parameters] -.-> SEARCH[Proposed calibration driver]
    SEARCH -.-> FORWARD[Existing forward and energy calculation]
    FORWARD --> MATCH[Align simulated and observed quantities]
    BOUND --> MATCH
    MATCH --> POLICY{Comparison policy}
    POLICY --> SAME[Same weather and operating conditions]
    POLICY --> NORM[Explicit normalisation to common conditions]
    SAME -.-> LOSS[Training objective and constraints]
    NORM -.-> LOSS
    LOSS -.-> SEARCH
    SEARCH -.-> FREEZE[Freeze selected physical parameters]
    FREEZE -.-> HOLD[Evaluate untouched temporal holdout]
    HOLD -.-> DECISION[Accept, reject or collect better data]
```

Since 15 November 2026 (WP12) `dt-calibrate` implements this composition for a few
global parameters and one meter series, with a fixed run budget, training months for the
search and untouched holdout months; see [calibration](calibration.md). Before that
there was no physical-parameter search driver for it. The preserved
`model3.calibrate` path fits energy-signature change points and coefficients;
it does not optimise the shared building's envelope or operating parameters.
Start with a small external orchestrator calling existing workflows, with
parameter bounds, a finite evaluation budget,
run fingerprints and an explicit objective. Do not overwrite source inputs or
optimise against the final holdout.

Prefer simulating observed weather and operations when feasible. Forward weather
currently requires a complete non-leap EPW year, so measured weather needs a
reviewed adapter. Fitting both series and predicting at common weather is an
alternative normalisation policy, with additional model uncertainty and possible
extrapolation. Common weather alone does not normalise occupancy, setpoints,
meter boundaries or missing observations.

Use identical targets, such as simulated electricity grid import versus measured
electricity import. Useful thermal demand versus that meter is not an admissible
calibration residual. Use training for selection, validation for tuning if needed,
and an untouched test period for the final claim. Multiple envelope/airflow/use
combinations can explain the same energy: calibration need not identify unique
physical parameters.

## 5. Preparing a building stock

```mermaid
flowchart LR
    RAW[Immutable cadastral, GIS, survey and EPC sources] --> CLEAN[Source-specific cleaning and projection]
    CLEAN --> SELECT[Reviewed archetype rules]
    LIB[Versioned envelope, use and system libraries] --> SELECT
    SELECT --> CAD[Existing cadastral preprocessor]
    CAD --> TABLE[Geometry tables and inference report]
    CLEAN --> GEO[Retained footprints for detailed shading]
    TABLE --> PF[Project preflight and quantity review]
    GEO --> PF
    PF --> PLAN[Dataset or study configurations]
    PLAN --> SOLVE[Existing forward workflows]
```

Use `runners/generate_cadastral_inputs.py` and [its guide](cadastral_preprocessor.md)
for supported inference. Keep source-specific adapters outside solver packages.
Retain original IDs, source versions, units/CRS, joins, defaults, overrides and
unresolved rows. Missing attributes become explicit assumptions or rejections,
never silent zeros. Tables cannot reconstruct footprint coordinates; they support
off/supplied shading, whereas detailed shading needs original GeoJSON geometry.

For larger stocks, preflight first and, when needed, partition by stable building
IDs while preserving shading context. Measure preprocessing, solve and reporting
cost separately before adding parallel workers or persistent caches.
