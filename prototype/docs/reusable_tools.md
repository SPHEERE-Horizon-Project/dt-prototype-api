# Reusable workflow tools — implemented 12 November 2026

These additions implement the first reusable-tool stage of the
[architecture review](critical_review_20261111.md). They keep the existing
physical and inverse equations and original input datasets. Use the same main
Python environment described in [installation](installation.md); source execution
requires `PYTHONPATH=src`. All output directories below must be new.

## Shared solver catalogue

`common/solvers.py` owns forward family names, temporal resolution, dynamic
networks, collapse capability, common-CLI availability and comparison ordering.
CLI choices, study/pipeline selection and the pipeline schema generator use it.
The thermal comparison contains five family/network selections; the historical
energy comparison additionally includes the linear-solar and fixed-utilisation
VBDD variants. Their order is preserved.

A new solver still needs an actual physical adapter in
`Energy_carriers/adapters.py`, meaningful contract/physics tests and appropriate
option handling. Registering a name alone does not implement a solver.
Regenerate structural schemas with `python scripts/build_input_schemas.py` after
changing capabilities. There is no dynamic plugin discovery or new dependency.

## Optional diagnostics policy

`full` remains the default. It produces the existing sensitivity calculations,
numerical comparisons, figures and zone report pages. `core` keeps the selected
thermal models, ancillary/renewable inputs, service/carrier/meter calculations,
interval/monthly/annual exports, balance checks and numerical comparisons. It
omits additional linear-conversion/PV-factor sensitivity runs, their four output
files, figures and zone Markdown appendices. Its report identifies this policy.

```powershell
python runners/run_Energy_carriers.py --config configs/example.json --energy-config configs/energy_example.json --engine Monthly_SS --diagnostics core --output outputs/energy_example
```

The policy is also supported by thermal-family commands when `--energy-config`
is supplied, by pipeline `energy.diagnostics`, and by study profile/row
`diagnostics`. It is rejected for thermal-only study jobs. Reuse pipelines cannot
change an existing run's diagnostics; they reuse the recorded artifacts.
`engine=all` retains all historical model alternatives even in `core` mode.

Pipeline fragment (inside a complete existing pipeline configuration):

```json
"energy": {"mode": "run", "engine": "Monthly_SS", "diagnostics": "core"}
```

The policy and source/code hashes are recorded in the energy manifest. A smaller
output inventory is deliberate only when `core` is explicitly selected; default
full output regression retains the original inventory.

## Seeded paired studies

```powershell
python scripts/sample_study.py --config configs/sampling_example.json --output outputs/sampled_plan
python runners/run_Study.py --config outputs/sampled_plan/study.json --output outputs/sampled_results
python runners/run_Study.py --config outputs/sampled_plan/study.json --output outputs/sampled_results --resume
```

The supplied example draws three infiltration/WWR samples and reuses each draw
at heating setpoints 20 and 19 degrees C: six forward jobs. Its bounds are
illustrative, not inferred building-stock distributions. Generated files are
`samples.csv`, `runs.csv`, `study.json`, a copy of the sampling definition and
`sampling_manifest.json`. The manifest records source hashes, script hash, seed,
NumPy/random-generator version, attempts, rejections and generated-file hashes.
The existing study runner owns physical preflight, execution and verified resume.

The sampling contract requires schema 1.0, a valid existing `study_template`,
positive `sample_count`, explicit nonnegative integer `seed`, `parameters` and
`scenarios`. Parameters use supported study numeric override names, plus integer
`n_floors` and `zone_count`. Available distributions are:

| Distribution | Fields | Meaning |
|---|---|---|
| `uniform` | `low`, `high` | Continuous uniform draw in the declared range |
| `integer` | Integer `low`, `high` | Discrete uniform draw, both endpoints included |
| `choice` | Unique numeric `values` | Equal-probability discrete values; integer fields require integer values |

Scenarios declare unique `scenario_id`, `profile_id` and optional fixed
`overrides`. Fixed overrides cannot replace sampled columns or generated IDs.
Rows share `sample_id` and uncertain values across scenarios; `seed` remains
provenance metadata in the study itself. Scenarios and samples are not additive
parts of the same building.

Optional inequalities compare sampled columns, for example:

```json
"constraints": [
  {"left": "heating_setpoint_C", "op": "<", "right": "cooling_setpoint_C"}
],
"max_attempts": 1000
```

Rejection sampling conditions the joint distribution; it does not preserve the
original marginals after filtering. The default attempt budget is 100 times the
requested sample count. Exhaustion raises an error without silently reducing
sample count. Arbitrary covariance matrices and correlated normal distributions
are not implemented: use an explicit external design for those requirements.
Generated CSV syntax is checked; physically inadmissible ranges still fail the
existing preflight. Use `run_Study.py --prepare-only` to review a new design first.

Library/setup paths are resolved in the generated plan; the study runner creates
the private per-job source snapshots at execution. Keep the sampling definition
and completed study inputs/results together to reproduce the experiment.

## Energy-intensity and paired-savings post-processing

After the `outputs/energy_example` command above:

```powershell
python scripts/postprocess_energy.py --criteria configs/postprocess_example.json --output outputs/energy_kpis
```

The example uses the five-building `Monthly_SS` results and explicit net floor
areas in `data/examples/kpi_floor_areas.csv`. Those fixture areas are sums of the
existing tabular zone areas; review the area definition for real projects.
No new simulation is performed by post-processing.

Criteria require schema 1.0, `criteria_id`,
`area_basis: "conditioned_net_floor_area_m2"`, a `floor_areas` CSV and a nonempty
`runs` list. The area table has exactly `building_id,floor_area_m2`, with string
IDs and positive finite values. Each run selects an explicit `run_id`,
`scenario_id`, optional `sample_id`, results directory, model and representations.
Use `native_single_zone` and `sum_of_independent_zones` together when selecting
the native cases of a mixed portfolio. Selecting native and collapsed results
for the same building-month is rejected.

To compare two completed runs, add the second selection and a pair:

```json
"pairs": [{"baseline": "baseline", "alternative": "retrofit"}]
```

The strings refer to criteria `run_id` values. Paired comparisons require the
same sample ID, building/year support, model, representation, resolution, area
basis, thermal boundary/exclusions and weather-file hash. Different scenarios
can change physical/system assumptions; different weather requires a separate,
explicit normalisation workflow. Source manifests must report completion and
their selected building cases must agree with the tables.

Outputs:

- `kpis.csv`: building and portfolio grid import, intensity, and requested paired
  savings in kWh and percent; source/scenario/sample/model/boundary/year identities,
  coverage, units and status are retained.
- `criteria.json`: the exact interpreted criteria.
- `postprocessing.json`: source/criteria/script hashes, selections, area basis,
  conventions, missing-data policy and output hashes.

Each building-year needs twelve unique months and a reviewed area. Missing data
is rejected, not replaced by zeros. Portfolio intensity is total energy divided
by total selected area. Savings are baseline minus alternative, including
negative results. A zero baseline gives a blank percentage with
`undefined_zero_baseline` status. These are simulated scenario differences, not
qualified measured M&V savings or confidence intervals.

The criteria use one area table. For sampled or scenario geometry that changes
floor area, prepare a corresponding area table and separate criteria for that
design. Never reuse a fixed area merely because the building ID is unchanged.

To analyse a generated study, use each completed job's `results` path from the
study manifest and its row IDs/sample IDs. Do not reconstruct hashed directories.
This keeps source selection explicit without coupling the KPI script to one
study-folder naming scheme.

## Coincident portfolio peaks

For already loaded native Dynamic_RC result frames sharing the same load boundary:

```python
from dt_prototype.Dynamic_RC.postprocessing.kpi import portfolio_coincident_peaks

peaks = portfolio_coincident_peaks({"building_a": frame_a, "building_b": frame_b})
```

The result contains `coincident_peak_heating_kw` and
`coincident_peak_cooling_kw`: the maximum of aligned sums of interval powers.
The helper rejects irregular, duplicated, missing or mismatched time axes,
nonfinite loads and incorrect native heating/cooling signs. It does not infer
meter boundaries from power-column names. Legacy `portfolio_kpis` outputs remain
unchanged; their TOTAL peaks are sums of individual building peaks.

Validation and backup provenance are recorded in the
[implementation report](implementation_20261112.md).
