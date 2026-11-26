# Choosing and comparing forward and inverse methods

See the [software map](architecture.md) for interfaces and
[workflow diagrams](workflows.md) for current compositions and proposed calibration.

Choose the calculation method for the question and available data. The
[modelling walkthrough](<parametric_sequential_runs.md>) starts with Monthly_SS
to demonstrate the input/result chain; that choice is a starting example.
The software supports the other forward families and inverse backends below.
See [installation](<installation.md>) for their environments and the
[advanced workflow reference](<running_forward_and_inverse.md>) for runner commands.

## Forward: predict demand from physical building assumptions

The four families accept shared project inputs from either GeoJSON or tables.
They can export useful thermal demand or pass it to the shared Energy_carriers
layer. Select a method explicitly when testing one modelling assumption.

| Method / selector | Useful when | What to review in a comparison |
|---|---|---|
| Dynamic_RC, `model=5R1C` or `7R2C` | Timestep behaviour, temperatures, controls and dynamic load profiles matter | Network, timestep, initial/warm-up assumptions and genuine interval loads; the networks need not agree |
| Monthly_SS | Monthly heat balances and annual scenario comparisons are sufficient | Schedule aggregation, gains/losses and utilisation assumptions; monthly totals cannot reconstruct hourly peaks |
| Monthly_SS_simplified, `zone_mode=sum`, `collapsed` or `both` | A simplified monthly balance and the effect of aggregating zones are the questions | Independent-zone sum and collapsed building are alternative representations; aggregation can change results |
| Monthly_SS_VBDD | Variable-base degree-day balances, solar surrogates or utilisation sensitivities are the questions | `vb_solar=direct` or `temperature_linear`, utilisation choice and sum/collapsed representation; label each variant |

**Ideal-load split (Dynamic_RC).** With `plants = false` the ideal heating and cooling
loads are delivered 65 % to the air node and 35 % as radiation, the default kept since
before 0.7. `dynamic.ideal_load_convective_fraction` (0 to 1) sets another split; 1.0
corresponds to an ideal air system. On the five example buildings 1.0 gives annual heating
2–7 % and cooling 5–12 % lower and peaks 20–28 % lower than 0.65
([report](../reports/wp16_ideal_load_20261115/README.md)). The setting is refused with
`plants = true`, where the system templates carry their own fraction. The monthly
solvers have no such split and are not affected.

Assess execution time on your representative stock before making throughput
claims. More temporal detail does not establish better measured accuracy without
validation. Detailed urban shading also depends on the geometry route: original
GeoJSON coordinates are required; tabular geometry supports off/supplied factors.

### Compare forward methods in a sequential plan

Use the walkthrough's `house` profile and save the following as a **separate**
run CSV selected by a separate study JSON. Keep its setup, weather, envelope,
operation, zone count and shared systems fixed. The profile must not supply a
nonblank `model`; the supplied walkthrough profile does not.

```csv
run_id,profile_id,input_mode,zone_count,engine,model,zone_mode
rc5,house,tabular,3,Dynamic_RC,5R1C,sum
rc7,house,tabular,3,Dynamic_RC,7R2C,sum
qss,house,tabular,3,Monthly_SS,,sum
simplified,house,tabular,3,Monthly_SS_simplified,,both
vbdd,house,tabular,3,Monthly_SS_VBDD,,both
```

Rows execute sequentially with explicit method selections. Consolidated
`annual.csv` and `monthly.csv` retain `study_run_id`, model and representation;
compare matching building/service/period quantities. `zone_mode` controls the
simplified and VBDD representations; it does not collapse the native Dynamic_RC
or Monthly_SS zone model. No `compare_to` is requested above: these rows study
method differences, rather than assert equality. Keep separate columns for
weather/system/geometry changes when introducing those sensitivities later.

For an existing comparison bundle, use `engine=all`. With `workflow=energy`
it includes both RC networks, the monthly families and the existing VBDD and
curve/PV sensitivity cases. It is broader than the five explicit rows above.
With `workflow=thermal`, `all` runs both RC networks and one selected variant
per monthly family. Details and equality-test selection are in
[sequential validation](<sequential_validation.md>).

## Inverse: fit and predict an observed energy series

Inverse methods need interval energy, weather, identities and an explicit
train/validation policy. Geometry is unnecessary for measured-only fitting.
They estimate statistical energy relationships; they do not automatically
calibrate physical conductances, capacitances or installed plant. For that, use
`dt-calibrate` ([calibration](calibration.md), 0.7.0), which adjusts a few global forward
inputs against one meter and scores untouched holdout months.

| Backend / selection | Suitable input and purpose | Additional requirement |
|---|---|---|
| `5p_monthly` | Complete calendar-month energy; bounded five-parameter signature, baseload and temperature response | Main environment; sufficient seasonal/held-out information; irregular bills are not forced into this model |
| `opendsm_billing` | Actual billing intervals and hourly weather; billing baseline/prediction | Isolated OpenDSM worker, contiguous eligible training bills and native data-sufficiency checks |
| `opendsm_hourly`, `variant=nonsolar` | Genuine hourly energy/weather; hourly statistical baseline | Isolated worker and supported complete-day/calendar coverage |
| `opendsm_hourly`, `variant=solar` | Genuine hourly energy/weather with a solar explanatory term | Same worker plus complete nonnegative GHI; fitted solar response is not a physical PV calculation |
| `opendsm_daily` | Daily energy, or hourly energy summed to complete local days; daily statistical baseline | Isolated worker; standard or UTC clock; a day with a missing, invalid or held-out hour stays missing. Added 15 November 2026 (example `configs/inverse_daily_example.json`) |

OpenDSM therefore covers hourly, daily and monthly analysis: for monthly
(billing) analysis of an hourly series, `opendsm_billing` first sums the hours to
complete calendar months, exactly as for actual bills. An acceptance policy that
assesses an `opendsm_daily` run needs a fourth `maximum_CV_RMSE_pct` entry,
`opendsm_daily`; policies with the original three entries remain valid for the
other backends. The registry of all methods is in [method registry](method_registry.md).

In one inverse configuration, `models` can select several backends. The supplied
[synthetic example](<../configs/inverse_synthetic_example.json>) demonstrates all
four selections on the same series with training and held-out data. It is
software evidence, not measured-building accuracy evidence. A 5P-only example
is [inverse_5p_example.json](<../configs/inverse_5p_example.json>).

Use `operation=fit` to estimate and save models, `predict` to use saved models
without fitting, and `evaluate` to score compatible observations. Compare
`comparison_metrics.csv` on its common monthly support, then inspect
`metrics.csv`, `predictions.csv`, warnings, qualification status and coverage.
Native billing/hourly scores use different resolutions and should not be
ranked as if they represented identical observations. See the
[inverse contract and outputs](<inverse_models.md>).

**TOWT.** The OpenDSM hourly and daily baselines replace a classical
time-of-week-and-temperature (TOWT) implementation: use `opendsm_hourly` or
`opendsm_daily` where a TOWT baseline would be used. The registry lists `towt` as
`superseded` (decision of 20 November 2026), and selecting it names these two
backends. Likewise, `opendsm_daily` replaces a native daily change-point model: the
registry lists `cp_daily` as `superseded` by it.

## Combining forward and inverse work

You can fit inverse methods to completed forward results using `energy_run`
or `thermal_monthly` adapters, or enable inverse analysis in the forward
pipeline. Fit hourly backends only to genuine dynamic interval exports;
monthly forward totals do not contain an hourly load profile. An inverse fit
to a simulation describes that simulation's response; it does not validate
the physical model against measured data.

The current CSV study layer orchestrates **new forward calculations only**.
It can vary forward solvers and their supported options row by row. For
inverse-only, combined forward/inverse, or reuse workflows, use the existing
inverse/pipeline configurations and runners described in
[advanced workflows](<running_forward_and_inverse.md>). Multiple inverse
backends can already be selected within one inverse job; inverse jobs are not
yet rows in the forward study CSV.

For comparisons, preserve the same building/zone identity, weather, carrier,
meter boundary, scenario, period and eligible observation support. Useful
heating demand and electricity grid import are different targets. Inverse
meter predictions already represent delivered/meter energy and must not be
passed through Energy_carriers/PV accounting again. Keep fitting and held-out
evaluation separate; a successful fit alone is not predictive validation.

Same-method GeoJSON/tabular parity, cross-method differences, statistical
holdout performance and historical regression answer different questions.
[Test selection](<sequential_validation.md>) explains their expectations;
[validation status](<validation_status.md>) records what has actually been checked.
