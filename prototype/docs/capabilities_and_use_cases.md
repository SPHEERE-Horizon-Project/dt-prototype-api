# DT-Prototype: capabilities and use cases

## What it is
DT-Prototype (v0.7.0) is a Python calculation core for building and urban-district digital twins. It estimates how much thermal energy buildings need, fits statistical models to measured or simulated energy data, and passes the results to asset assessment. It runs from the command line (Python 3.12) and is reproducible, versioned and tested.

It does not do live sensor ingestion, state estimation or control. A twin application can build those on top of its calculations. Since 0.7.0 it also computes a catalogue of KPIs, simulates a measured weather year, compares simulations with meters and calibrates a few global physical inputs against a meter (see [release 0.7.0](release_0_7_0.md)).

## Capabilities

**1. Building and district inputs**
- It reads projected GeoJSON footprints or tabular geometry (buildings, zones, surfaces).
- It reads envelope archetypes, occupancy schedules, system templates and EPW weather files.
- Cadastral rules can generate archetype inputs.
- Preflight checks validate inputs before a run.
- A project workbook (`dt-project-workbook`) holds a whole tabular project in one Excel file and compiles it into these inputs.
- A measured station year (hourly CSV, global irradiance only allowed) becomes an EPW (`dt-weather-from-measured`, Erbs split, solar timing diagnostic).

**2. Forward thermal-demand solvers**
Pick the method that fits the question:
- **Dynamic_RC (5R1C / 7R2C):** hourly or sub-hourly dynamics, temperatures, controls and peak loads.
- **Monthly_SS:** semi-stationary monthly balance, for screening and scenario comparison.
- **Monthly_SS_simplified:** reduced zone-sum or collapsed-building representations, to test aggregation sensitivity.
- **Monthly_SS_VBDD:** variable-base degree-day balances with solar and utilisation variants.

All four share one wall-dynamics chain (ISO 13786 / VDI 6007) and one EN ISO 9806 solar collector model.

**3. Energy carriers and metering**
- It converts useful thermal demand into delivered energy, with explicit efficiencies, renewables, batteries and balance checks.

**4. Inverse (data-driven) modelling**
- It fits, predicts and evaluates statistical models on hourly, billing or synthetic data. These include 5-parameter change-point and dynamic models. An optional OpenDSM backend is available as a separate worker.
- Outputs are predictions, residuals, metrics and saved models.
- These fits do not tune physical building inputs; `dt-calibrate` does that separately (signature-guided or sampled search of up to a few global inputs, training months only, untouched holdout months). Since 18 November 2026 the `bridge` method estimates infiltration and set point through the monthly balance equations themselves. It uses several measured years, meter and sub-meter attribution (AHU heat meter, second carrier), and reports a covariance, a joint confidence region and a meter-efficiency Type B term ([calibration](calibration.md#bridge-method)). Since 19 November 2026 it also gives the normalised reference-year result with an uncertainty band, a cross-check against the inverse model's normalisation and a calibration card per run ([worked example](bridge_calibration_example.md)).
- `dt-align` joins a forward run with meters month by month on the same carrier and meter boundary.

**5. Studies and pipelines**
- Sequential and parametric studies include seeded paired sampling.
- Pipelines chain prepare → forward → energy → inverse → assessment.
- Outputs include KPI post-processing, coincident-peak calculation, diagnostics policy and provenance manifests.
- Recipes (`dt-recipe`) run facts, weather, forward, pipeline, inverse, calibration, alignment and KPI stages from one file.

**5a. KPIs**
- `dt-kpi` computes the SPHEERE catalogue (70 codes, 107 variants in `configs/kpi_catalogue.csv`) from completed runs, building facts, inverse fits, meter alignments, sensors and recorded values: 34 codes calculated, 29 recorded, 7 planned for a later release ([KPI layer](kpi_layer.md)).

**6. Asset assessment**
- Standalone LCC, LCA and Circularity (MCI) calculators work from asset quantity tables and an asset catalogue.
- An importer links their results to the energy outputs.

**7. Verification**
- A regression test suite, CI workflow and independent check scripts are included.
- Six verified Excel workbook companions document the monthly models (v0.7.0 edition, built after the 5R1C heat-capacity correction, with v0.6.0 and v0.5.1 kept as historical baselines).
- ASHRAE 140-2007 BESTEST comparison of Dynamic_RC, with the 5R1C heat capacity checked against ISO 13786/13790 and corrected in 0.7.0: every 5R1C output inside its reference range or borderline ([BESTEST validation](bestest_validation.md)).

## Use cases
- **Stock screening:** estimate annual and monthly heating and cooling demand across a district from GeoJSON and archetypes.
- **Retrofit and scenario comparison:** compare envelope, system or schedule changes using paired, seeded studies.
- **Peak and flexibility analysis:** use Dynamic_RC for hourly loads and coincident district peaks.
- **Method sensitivity:** compare solver families and zone-aggregation choices to see how much modelling assumptions drive the result.
- **Measured-data analysis:** fit baseline or change-point models to meter or billing data, compute M&V savings and their uncertainty (Guideline 14-2023 Annex B), and compare a measured-year simulation with the meters (performance gap).
- **Calibration:** adjust a few global inputs to a meter with a recorded holdout check, and report every equally good parameter set.
- **Comfort and resilience:** PMV, adaptive comfort, TM52 overheating and thermal autonomy from simulated or sensor series.
- **Lifecycle assessment of interventions:** combine energy results with LCC, LCA and circularity indicators.
- **Research and teaching:** use the transparent equations, workbook companions and evidence bundles to explain or audit each method.

## Limits to state alongside it
Regression and benchmark tests do not prove accuracy against measured buildings or compliance with a standard. Library values and factors are illustrative and need review before real use. Useful thermal demand, delivered energy and lifetime asset totals are reported separately and should not be mixed. Some third-party redistribution notices are still open before any public release.
