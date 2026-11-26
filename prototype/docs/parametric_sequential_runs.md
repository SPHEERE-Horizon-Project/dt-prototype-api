# From one building to sequential modelling tests

This is the main modelling walkthrough. Follow steps 1–8 in order, using the
same supplied building first. Detailed setup/CSV contracts and advanced limits
follow the walkthrough. The [glossary](<modelling_glossary.md>) defines file roles;
[validation status](<validation_status.md>) identifies recorded evidence.

| Stage | What you provide/do | Receipt to inspect |
|---|---|---|
| Install | Main Python environment | Import and command help succeed |
| Choose scope | Demand/energy, method, zoning and reviewed sources | Required inputs and assumptions are identified |
| Prepare | One setup JSON, or existing dataset | Private project/geometry/library files; passed preflight |
| Calculate | One explicitly selected method | Complete manifest and numerical result tables |
| Inspect | Select one result identity and boundary | Annual/monthly demand, carrier energy and zone detail |
| Plan a study | Study JSON and one authored CSV row per job | Resolved recipes and prepared status |
| Execute | Ordered jobs and verified resume | Run log, manifests and consolidated numerical results |
| Compare/test | Appropriate same-method pairs or method comparisons | Comparison assertions and the relevant regression evidence |

## 1. Install the main environment

Follow [installation](<installation.md>). All commands below run from the
prototype root, where `pyproject.toml` and `runners/` are located, using the same
explicit `.venv` interpreter. No activation is required. If you already have an
equivalent installed environment, substitute its interpreter consistently.

The first forward model and the sequential comparison plans need only the main
environment. Add the isolated OpenDSM worker only for that backend or complete
release tests. Stop after a nonzero command exit code and inspect its message.

## 2. Choose the modelling task and required inputs

The worked example uses **Monthly_SS plus shared delivered-energy conversion**.
This gives one method and a manageable annual/monthly output before introducing
a comparison bundle. Select a different method for your modelling needs using
the [forward/inverse selection table](<solver_selection.md>).

| Task | Calculation path | Additional requirement |
|---|---|---|
| Useful thermal demand only | Selected thermal method; study `workflow=thermal` | Geometry, weather, envelope/schedule/system library references and operating settings |
| Demand plus carrier energy, renewables, cost/carbon | Thermal method followed by `Energy_carriers`; study `workflow=energy` | Explicit energy JSON with every building's service and carrier assumptions |
| Physical-asset assessment | Optional forward pipeline stage | Separately prepared quantities and external LCC/LCA/MCI results |
| Statistical fit/prediction from energy observations | Existing inverse runner | Observation/weather/identity contract; see [advanced workflows](<running_forward_and_inverse.md>) |

There are four thermal families: Dynamic_RC (5R1C or 7R2C), Monthly_SS,
Monthly_SS_simplified and Monthly_SS_VBDD. `engine=all` executes a comparison
bundle, not a single model. It is introduced at step 8. Use the
[solver-selection guide](<solver_selection.md>) to choose among forward families
and inverse backends, including a sequential CSV example that compares forward
methods. The first method below is an introductory choice, not a restriction.
Inverse comparisons are available through the inverse runner/pipeline; the
current study CSV orchestrates forward runs only.

### Minimum input checklist

| You must identify | Where the detail comes from |
|---|---|
| Building ID and geometry | Rectangle dimensions in a setup recipe, or a reviewed existing GeoJSON/tabular dataset |
| Floor grouping and operation | Explicit zone count and end-use keys for the active groups |
| Location/weather and calendar | An explicit EPW and supported non-leap calendar/resolution; one weather file per project/job |
| Envelope | Exact key in a reviewed envelope library, including constructions, glazing, infiltration and mass assumptions |
| End-use schedules | Exact schedule keys, with gains, setpoints, ventilation, DHW and relevant controls |
| Technical systems and renewables | Consistent geometry template assignments and shared energy service/renewable records |
| Output scope | Chosen method, representation and thermal/energy boundary |

Background libraries must exist before a compact identifier can select them.
The software does not infer missing material properties, occupancy, tariffs or
installed equipment simply from location, construction age or a component name.

### What controls each assumption?

| Assumption | Controlling input / important precedence |
|---|---|
| Shape, area, floors, height and group count | Setup `building` recipe; explicit CSV numerical overrides regenerate the geometry |
| Weather and project controls | Base project JSON; a study `weather_id` resolves to an explicitly registered EPW |
| Constructions and WWR | Selected envelope-library key; job scalar overrides create private library variants |
| Zone operation | Selected schedule records; named lower/middle/upper end uses override the main fallback |
| Infiltration | Schedule override, when present, takes precedence over the envelope scalar; preparation updates both for an explicit job override |
| Shared generator performance/carriers | Energy JSON; a system profile declares the energy file and heating/cooling template assignments together |
| Shared PV/solar thermal | Energy JSON roof coverage and production/matching settings; legacy geometry tags alone do not activate/deactivate shared production |
| Physical asset quantities | Separate auto/direct inventory; these do not set simulation plant limits or enable storage dynamics |

The supplied [setup example](<../configs/parametric_example.json>) describes building
`1`: a 300 m2 rectangle, aspect ratio 4/3, six 3 m storeys and three groups.
The ground floor uses `services`; middle and top use `residential`. Envelope
`1981-1990`, heating template `s8` and cooling `s1` refer to supplied libraries.
The energy record has no PV and 5% solar-thermal roof coverage. Library values,
factors and prices are illustrative. `net_floor_coeff=1` uses gross plate area
as conditioned area; review that approximation for a real building.

Use this example unchanged first. To make your own model, copy it to a new
unused filename alongside it in `configs/`, review the fields and library
choices, and prepare a new output directory. Keeping the copy in the same folder
preserves its relative project/energy paths. Never edit the supplied fixtures
or a completed run's input snapshots to create a new scenario.

## 3. Prepare and inspect the building

```powershell
.\.venv\Scripts\python.exe runners/run_Prepare.py --config configs/parametric_example.json --output outputs/walkthrough_prepared
```

This creates input files and runs preflight; it does not calculate demand.
The expected console result is `preflight passed` and exit code 0.

| Prepared path | Inspect before calculating |
|---|---|
| `outputs/walkthrough_prepared/preflight.json` | Overall status and every failed/deferred check |
| `outputs/walkthrough_prepared/project.json` | Weather, library paths, calendar, operating controls and model boundary |
| `outputs/walkthrough_prepared/geometry/` | `buildings.csv`, `zones.csv`, `surfaces.csv`; floor groups 1/4/1, one roof and one ground boundary |
| `outputs/walkthrough_prepared/sources/` | Private weather and library snapshots; resolved source GeoJSON |
| `outputs/walkthrough_prepared/energy.json` | Service technologies, carrier factors and renewable assumptions |
| `outputs/walkthrough_prepared/preparation.json` | Original recipe, overrides, source hashes and scope |
| `outputs/walkthrough_prepared/pipeline.json` | Optional existing pipeline input; its default energy selector is broad, so the first calculation below selects one method explicitly |

Explicit zoning works even when all group end uses agree. For N floors, 1 zone
contains all floors; 2 groups are ground and all upper floors; 3 are ground,
all N-2 middle floors and top. Interfaces retain storage mass but have no
interzone conduction/airflow. A missing explicit zone count retains the legacy
automatic split/mass convention. See [zoning](<zone_representation.md>).

The rectangle can emit GeoJSON instead of tables by setting setup
`geometry_format=geojson` in your own copy. Both are generated from the same
shared geometry. Existing polygon/dataset preparation is covered by the
[dataset tutorial](<input_dataset_tutorial.md>); do not reconstruct polygons from
tables that no longer contain coordinates. Detailed shading requires GeoJSON.

## 4. Run one selected model

```powershell
.\.venv\Scripts\python.exe runners/run_Energy_carriers.py --config outputs/walkthrough_prepared/project.json --energy-config outputs/walkthrough_prepared/energy.json --engine Monthly_SS --output outputs/walkthrough_single
```

This executes Monthly_SS on the prepared native groups, then shared system and
carrier conversion. Check `outputs/walkthrough_single/manifest.json` for
`status=complete`. Output directories must be new; choose another name for a
new calculation. Do not attach legacy dynamic plants/PV conversion to the
shared sensible boundary: the supplied configuration already sets the required
switches. Optional moisture uses its separate documented contract.

## 5. Read the numerical results

The single energy runner and the study runner have different top-level table
names. Their manifests/logs point to the relevant result locations:

| Output | First single run | Sequential study root |
|---|---|---|
| Annual numerical results | `outputs/walkthrough_single/energy_annual.csv` | `outputs/walkthrough_study/annual.csv` |
| Monthly numerical results | `outputs/walkthrough_single/energy_monthly.csv` | `outputs/walkthrough_study/monthly.csv` |
| Narrative report/figures | `outputs/walkthrough_single/comparison_report.md` | Each active attempt's `result/energy/comparison_report.md` |
| Per-zone thermal demand | `thermal_zone_annual.csv`, `thermal_zone_monthly.csv` within the energy result | Same files in each job's active energy result |
| Service/zone allocations | `service_annual.csv`, `zone_service_annual.csv` and monthly counterparts | Same files in each job's active energy result |
| Execution evidence | Single run's `manifest.json` | `run_log.csv`, `manifest.json`, `events.jsonl`, `comparisons.json` |

For a quick view:

```powershell
Import-Csv outputs/walkthrough_single/energy_annual.csv | Select-Object building_id,model,representation,zone_heating_kWh,total_imported_carrier_kWh
```

Useful sensible heating including AHU is `zone_heating_kWh` plus
`ahu_heating_kWh`, with analogous cooling columns. Delivered energy and imported
carriers are separate quantities. Costs/carbon depend on the supplied factors.
Select building, method, representation and year/period before interpreting a
row; add `study_run_id` for a study. Do not add alternative model or source-route
rows together. See [terms and units](<modelling_glossary.md>).

Already-calculated examples are linked in the
[numerical-results index — optional archive](validation_archive.md).
It selects successful attempts rather than old failed/superseded folders.
Dynamic detail is under each result's `cases/`; interval energy can be `.csv.gz`.
An execution log, JUnit file or comparison assertion is not the numerical table.

## 6. Turn the same setup into a concise run plan

Create an unused folder `configs/user_walkthrough/` for your authored plan.
Save the following as `study.json` in it:

```json
{
  "schema_version": "1.0",
  "runs_csv": "runs.csv",
  "profiles": {
    "house": {
      "setup": "../parametric_example.json",
      "workflow": "energy",
      "engine": "Monthly_SS",
      "zone_mode": "sum"
    }
  },
  "stop_on_error": false
}
```

Save this as `runs.csv` in the same folder:

```csv
run_id,profile_id,input_mode,zone_count,footprint_area_m2,n_floors,envelope_id,compare_to
geo_3,house,geojson,3,,,,
tab_3,house,tabular,3,,,,geo_3
```

Both rows use the same building and Monthly_SS/energy profile, differing only
in emitted geometry format. The second row requests equality with the first.
Blank quantities inherit the recipe. Zero is an explicit value, not missing.
The extra geometry/envelope columns are reserved for the next step.

Only `run_id` and `profile_id` are mandatory CSV columns. Common settings belong
in a profile once; add explicit columns for quantities you vary. Paths resolve
against the file declaring them: study setup path relative to study JSON, base
project/energy relative to setup JSON, and physical inputs relative to project
JSON. Here `../parametric_example.json` deliberately points outside your plan
folder to the supplied setup. Point it to your own reviewed setup when ready.

The authored CSV is the queue. `run_log.csv` is generated execution evidence;
editing that derived log does not change what gets simulated.

## 7. Prepare, execute and resume the sequence

```powershell
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/user_walkthrough/study.json --output outputs/walkthrough_study --prepare-only
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/user_walkthrough/study.json --output outputs/walkthrough_study --resume
```

The first command should finish with `prepared`: inputs are ready but there
are no simulation results yet. The second should finish with `complete`, both
jobs complete in `run_log.csv`, and the declared check passed in
`comparisons.json`. Rows execute in CSV order. Study exit code 0 means prepared
or complete as requested; a failed job/comparison makes the study exit nonzero.

To add a geometry and envelope sensitivity, replace the CSV with this version,
retaining the same header and original two rows:

```csv
run_id,profile_id,input_mode,zone_count,footprint_area_m2,n_floors,envelope_id,compare_to
geo_3,house,geojson,3,,,,
tab_3,house,tabular,3,,,,geo_3
larger,house,tabular,3,500,8,,
renovated,house,tabular,3,,,After 2010,
```

`After 2010` is an exact key in the supplied `archetypes.json`; keys from a
different library may differ. The larger case regenerates every zone and surface
from its new dimensions. The sensitivity rows have no equality assertion:
changed physical inputs can legitimately change results.

```powershell
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/user_walkthrough/study.json --output outputs/walkthrough_study --resume
```

Completed jobs are skipped only if the full recipe, dependencies, calculation
code and saved attempt-file hashes still match. Metadata/header/default changes
can also change fingerprints; `--resume` does not mean “trust the same ID.”
Retries use new attempt folders. Source libraries are not edited. The CSV log
records effective shape and engine/model/zone/VBDD selections and workflow as well as
authored row values. Follow its active `results` path for detailed per-job data.

For a failed row, inspect `diagnostic`, its `preflight.json` and `execution.log`,
correct the authored source and resume. `stop_on_error=false` continues other
rows; true leaves later jobs pending. Disable a row with `enabled=false`.
Do not replace a failure/missing input with zero. Use one writer per study
output directory and keep calculation code/inputs stable during execution.

## 8. Choose the appropriate sequential check or software test

| Question | Run/check | Success means |
|---|---|---|
| Are inputs ready? | Preparation/preflight or study `--prepare-only` | Parsed paths, references and checked domains are ready; no accuracy claim |
| Does a first end-to-end pair work? | Supplied quick plan below | Same method in GeoJSON/tabular, declared pair passes |
| Do routes agree for each zoning/method option? | Supplied six-job matrix below | Same-method pairs pass for 1/2/3 zones; inspect method differences separately |
| Are retained original datasets preserved across formats? | Separate legacy plan below | Its declared five-building route pair passes |
| Did software behaviour regress? | Targeted/full pytest tiers in [validation guide](<sequential_validation.md>) | Declared unit/analytical/regression expectations pass |
| Is a release ready? | Developer [release/CI procedure](<release_and_ci.md>) | Complete required runtime/evidence/artifact checks, not just one successful solve |

```powershell
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_quick.json --output outputs/check_quick
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_example.json --output outputs/check_matrix
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_legacy.json --output outputs/check_legacy
```

Each creates its own run log and annual/monthly results. The matrix has six jobs,
not six pairs: one pair for each zone count. `energy/all` includes both RC
networks, the monthly alternatives, sum/collapsed cases where supported, and
existing sensitivity/report outputs. Other methods and representations are
alternative approximations, not universally equal answers.

The supplied mixed-use example becomes all-residential in its native one-zone
case. It is not an operation-preserving collapse of the mixed-use cases. For a
zoning-only sensitivity, first align operation across groups or document an
aggregate schedule. Keep legacy mass conventions separate from explicit zoning.

To exercise the new software interfaces without the optional OpenDSM tests:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_explicit_zoning.py tests/test_study.py -q
```

The complete suite, isolated worker and release audits belong to the
[test-selection guide](<sequential_validation.md>). Recorded counts/results live
on the [validation-status page](<validation_status.md>), not in this walkthrough.
The strict old frozen-reference audit currently has disclosed moisture/shading
differences; do not treat it as an expected-green beginner test.

## Continue into the reference sections

The sections below own exact setup/CSV fields, precedence, execution states and
current study limits. For surveyed districts use the [dataset tutorial](<input_dataset_tutorial.md>);
for inverse/reuse/assessment paths use the [advanced workflow reference](<running_forward_and_inverse.md>).
There is no parallel execution, persistent preprocessing cache or automatic
probabilistic sampler in this study layer. Three-zone moisture and coupled
interzone physics are not qualified by the sensible route checks.

## Setup contract

The new setup JSON uses `schema_version: "1.0"`. It requires `project_config`;
optional fields are `description`, `energy_config`, `pipeline_template`,
`geometry_format` and `building`. Paths resolve against the setup file.
Unknown fields are rejected. The setup/study boundary has explicit Python
validators; generated project/pipeline/library files continue through the
existing versioned JSON schemas and semantic preflight.

If `building` is omitted, the referenced project's geometry is used. With
`building`, required fields are `building_id` (text), `footprint_area_m2`,
`n_floors`, `storey_height_m`, `end_use` and `envelope`. Optional fields are:

| Field | Default / interpretation |
|---|---|
| `name` | Building ID |
| `shape` | `rectangle`; also L, H, T, U and courtyard (case insensitive) |
| `aspect_ratio` | 1; unrotated bounding-box length/depth |
| `wing_width_fraction`, `wing_depth_fraction` | 0.25 for nonrectangles; see [shape dimensions](<parametric_footprints.md>) |
| `orientation_deg` | 0; positive rotation of rectangle coordinates, using the existing helper convention |
| `zone_count` | 1; explicit whole-building/ground-upper/ground-middle-top split |
| `lower_end_use`, `middle_end_use`, `upper_end_use` | Main end use, where the group is active |
| `net_floor_coeff` | 1; conditioned net area / gross floor plate area |
| `heating_system`, `cooling_system` | `IdealLoad`; use reviewed templates for energy studies |
| `solar_technologies` | Empty; descriptive tags used by legacy plant paths |

Dimensions are SI. For rectangles, length = sqrt(footprint × aspect ratio)
and width = sqrt(footprint / aspect ratio). For other shapes the bounding box
is scaled by its occupied fraction, keeping the requested footprint area
exclusive of cut-outs/holes. Height = storeys × storey height. Uniform floor
plates and heights are the initial generator's scope. Net-floor coefficient
changes conditioned area and the partition-wall estimate, not the geometric
air volume (`VolCoeff=1`). No footprint, floor or zone multiplier is hidden.

The generator supports rectangle, L, H, T, U and courtyard footprints. See
[shape parameters, a single-run setup and the 36-job shape plan](<parametric_footprints.md>).
Existing GeoJSON polygons, holes and multipolygons remain usable through the
dataset route for more general footprints. Tabular inputs cannot reconstruct lost polygon
coordinates. Detailed shading requires GeoJSON; tabular supports off/supplied.

## A compact run table

```csv
run_id,profile_id,input_mode,zone_count,weather_id,envelope_id,engine,scenario_id,compare_to
base_geo,house,geojson,3,venice,1981-1990,Monthly_SS,baseline,
base_tab,house,tabular,3,venice,1981-1990,Monthly_SS,baseline,base_geo
retrofit,house,tabular,3,venice,After 2010,Monthly_SS,retrofit,
```

Each row is one job, possibly containing several buildings or calculation cases.
`engine=all` is deliberately a comparison bundle; it is not one thermal solve.
`run_id` identifies execution, `building_id` stays a physical identity, and
`scenario_id` identifies a physical/operational alternative. `sample_id` and
`seed` can record externally generated probabilistic samples; they do not invoke
a sampler or override the current ID-derived stochastic DHW seed.

Only `run_id` and `profile_id` are required CSV columns. Rows execute in file
order, not lexical ID order. Duplicate IDs (including case-only duplicates),
duplicate/unknown headers, ragged rows and invalid identifiers fail validation.
Use UTF-8 comma-separated files, decimal points and quoted cells containing
commas. IDs are text. Blank cells inherit; numerical zero is an explicit value.
`enabled=false` or `0` disables a row. A disabled row must still have a valid,
unique ID and a known profile, but its physical inputs are not opened.

The study JSON's `profiles` map names to `{setup, workflow, ...solver options}`.
`workflow` is `energy` (default) or `thermal`. Common solver settings belong in
the profile once. Add row columns only for values being varied. Study paths and
registry entries resolve against the study JSON, independently of the shell's
working directory.

| Optional CSV field | Resolution |
|---|---|
| `input_mode` | `geojson` or `tabular`; otherwise inherit setup/source format |
| `dataset_id` | Study `datasets` record `{geometry, geometry_format}`; replaces a parametric recipe |
| `weather_id` | Exact key in study `weather` mapping to an EPW |
| `envelope_id` | Exact envelope-library key applied to buildings in the job |
| `system_profile_id` | Study `system_profiles` record declaring `energy_config`, `heating_system`, `cooling_system` together |
| `zone_count` | Explicit 1/2/3; requires parametric or original GeoJSON geometry |
| `shape`, `wing_width_fraction`, `wing_depth_fraction` | Shape catalogue and proportions; require a parametric building recipe, with strict shape-specific bounds |
| `footprint_area_m2`, `aspect_ratio`, `n_floors`, `storey_height_m`, `orientation_deg`, `net_floor_coeff` | Numerical geometry sweep; requires a parametric building recipe. All zone/surface quantities are regenerated together |
| `end_use`, `lower_end_use`, `middle_end_use`, `upper_end_use` | Schedule keys; main use is the fallback, explicitly assigned group uses take precedence |
| `calendar_year`, `time_steps_per_hour` | Existing project controls; supported calendar/resolution constraints remain |
| `wwr`, `infiltration_ach` | Private envelope-library variants; existing schedule infiltration overrides are updated too |
| `heating_setpoint_C`, `cooling_setpoint_C` | Replace selected schedule entries with scalar temperatures for the entire year |
| `pv_roof_fraction`, `solar_thermal_roof_fraction` | Shared EnergyConfig roof coverage; zero disables production |
| `opaque_u_scale`, `window_u_scale` | Factor 0 < s ≤ 10 on the air-to-air U of external walls, roofs and ground floors (layered constructions: one conductivity factor for all layers; `u_value` form: U × s; refused above the film limit) and of windows (SHGC and frame unchanged) of the envelopes in use |
| `electric_gains_scale`, `dhw_scale` | Factor on the appliance and lighting profiles (radiant fractions unchanged) and on the DHW draw-off profile of the end uses in use |
| `ventilation_flow_scale`, `ahu_heat_recovery_eff` | Factor on the mechanical ventilation profile (AHU coil energy × s) and absolute sensible heat recovery 0–0.95 of the AHU blocks of the end uses in use |
| `heating_generation_scale` | Factor on every performance coefficient (efficiency or COP) of the setup buildings' `zone_heating` and `ahu_heating` technologies; refused if such a technology also serves another service or a moisture route |
| `engine`, `model`, `zone_mode` | Existing family, RC model and sum/collapsed/both selectors |
| `vb_solar`, `utilisation`, `eta_heating`, `eta_cooling`, `attenuation_heating`, `attenuation_cooling` | Existing VBDD controls; nondefault overrides require `engine=Monthly_SS_VBDD` |
| `compare_to` | A preceding same-method reference job; compare monthly and annual results after execution |
| `scenario_id`, `sample_id`, `seed` | Retained study metadata, not new calculation controls |

Scope is explicit: assignments/overrides apply to the whole selected job, not a
hidden building subset. Prepared heterogeneous districts retain their own
assignments unless an override is supplied. For different per-building choices,
prepare the assignment dataset in Python and select it with `dataset_id`, or
partition the stock into jobs. A direct tabular `end_use` override applies to
all its zones; group-specific reassignment/repartitioning needs original
GeoJSON/parametric geometry. Do not expect a change to the main end-use fallback
to replace explicitly named lower/middle/upper uses in a GeoJSON recipe.

Precedence is base project and setup geometry, selected dataset/weather/system
references, explicit CSV assignments, then scalar library/energy overrides.
Solver options resolve from profile to nonblank CSV cell. Library values stay
in libraries. Profile/system selections do not invent capacities or assert that
different HVAC topologies are scientifically interchangeable.

For a numerical geometry sweep, the same `house` profile can drive, for example:

```csv
run_id,profile_id,input_mode,footprint_area_m2,n_floors,zone_count,engine
small,house,tabular,200,3,3,Monthly_SS
large,house,tabular,500,8,3,Monthly_SS
```

Dimensions cannot silently rescale an arbitrary surveyed dataset: selecting
`dataset_id` removes the parametric building recipe, so dimension overrides then fail.

Setpoint overrides are intentionally scalar, including hours formerly using
setbacks. Use a schedule-library variant to preserve time-dependent operation.
The existing active-setpoint conventions (>17 C heating, <27 C cooling) remain
part of the monthly preparation. An entire annual scalar profile can therefore
change availability as well as temperature. Source libraries are never edited.

## Execute and resume sequentially

```powershell
# Resolve and preflight each row, without solving.
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_quick.json --output outputs/my_plan --prepare-only

# Execute the prepared plan. Prepared status is not a completed simulation.
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_quick.json --output outputs/my_plan --resume

# Broader six-job comparison, using both source routes and 1/2/3 zones.
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_example.json --output outputs/my_comparison

# Resume failed/interrupted work or verify completed jobs without rerunning them.
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_example.json --output outputs/my_comparison --resume
```

`run_log.csv` is the single human-readable execution log: original row settings,
effective shape and engine/model/zone/VBDD selections and workflow, state, attempt folder,
fingerprint, result path and diagnostic. Disabled comparison rows do not request
equality checks. `manifest.json`
also records each fully resolved recipe, all effective solver options, input
dependency hashes and current calculation-source hashes. `events.jsonl` retains
the transition history. Each attempt has `recipe.json`, `preflight.json`,
`execution.log`, private input snapshots and existing engine/pipeline outputs.
`monthly.csv`/`annual.csv` consolidate successful jobs with `study_`-prefixed row
identities. Static asset totals remain in their own assessment output; they are
not multiplied by solver count.

Successful completed jobs are skipped on resume only when the resolved recipe,
all dependency/source hashes and every saved attempt-file hash still match.
Changed inputs, changed code or altered result bytes create a new attempt.
Existing attempts remain intact. `pending`, `running`, `prepared`, `complete`,
`incomplete`, `failed`, `interrupted` and `disabled` are distinct states.
`stop_on_error=false` (default) continues to independent rows; true leaves later
rows pending. Failed preparation/execution never becomes a successful zero.
The CLI exits nonzero if a job or declared comparison fails.

Use one process per study output directory. Parallel execution, concurrent
writers and a persistent preprocessing cache are outside this implementation.
On Windows the study runner uses native extended-length paths for its output
tree while preserving descriptive solver filenames. Manifest paths may show
the `\\?\` prefix; ordinary paths still locate the same files.
Do not edit input files or calculation code during a run: source stability is
checked and a changed job must be retried. Physical weather is still one EPW
per project; split multi-climate stocks into separate jobs.

## Assessment and calculation boundaries

An optional setup `pipeline_template` carries an existing forward assessment
configuration. It requires an explicit `energy_config`. Selected external
asset results and resolved-quantity files are copied into the attempt; existing
pipeline validation remains authoritative. Quantities are prepared separately
using `run_Asset_quantities.py` and the generated `project.json`.

The first study layer supports new forward runs only. Existing standalone
inverse fitting, forward/inverse combined pipelines, and compatible energy
reuse remain available through their established runners; study setup rejects
inverse analysis/reuse templates instead of silently rebinding them. Reusing
thermal demand with changed systems/tariffs is not implemented here. Saved
energy reuse still requires a compatible energy configuration.

No automatic LCC/LCA/MCI valuation, inventory-to-plant resizing, zone-specific
HVAC dispatch, daylight simulation, roof glazing, face-specific WWR or
interzone coupling is introduced. Equivalent thermal layers are not physical
LCA material inventories. System and asset design association remains explicit;
inventory kW/kWh/L do not imply simulated capacity/storage behaviour.

See [zoning and interface mass](<zone_representation.md>) and the
[test selection and comparison plan](<sequential_validation.md>).
