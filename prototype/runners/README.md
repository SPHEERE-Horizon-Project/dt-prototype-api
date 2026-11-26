# Runner reference

Follow the [modelling walkthrough](<../docs/parametric_sequential_runs.md>) from
installation through a first model and sequential tests. This page is the
launcher catalogue. The [glossary](<../docs/modelling_glossary.md>) distinguishes
preparation, simulation, pipeline and study files.

| Entry point | Responsibility |
|---|---|
| `run_Prepare.py` | Compile and preflight one concise setup; no solve |
| `run_Study.py` | Execute an authored CSV in order; `--prepare-only` and verified `--resume` |
| Component thermal runners | Execute a selected thermal calculation |
| `run_Energy_carriers.py` | Selected thermal method(s) followed by shared conversion |
| `run_Pipeline.py` | Existing forward/reuse/inverse orchestration and optional stages |

Use the same main interpreter from [installation](<../docs/installation.md>).
Commands below use `python` as shorthand for it, from the prototype root.
Standalone output folders must be new; study resumption is explicit. For
specialist inverse/reuse/assessment sequences, see the
[advanced workflow reference](<../docs/running_forward_and_inverse.md>).
The [solver-selection guide](<../docs/solver_selection.md>) covers choosing and
comparing forward methods and inverse backends for different modelling needs.

`run_Preflight.py --config configs/pipeline_example.json` checks inputs without
solving/fitting; `--kind inverse` accepts an inverse configuration. See
[preflight instructions](<../docs/input_preflight.md>).
`run_Measured_validation.py` assesses an existing inverse run against an explicit
holdout policy; see [measured-data validation](<../docs/measured_data_validation.md>).

`run_Pipeline.py` adds optional orchestration around the existing energy and
Assessment workflows. Its separate JSON configuration defaults assessment to
disabled; enabled runs can select LCC/LCA/MCI, check an auto/direct inventory,
and join externally computed asset totals. It can reuse completed compatible
energy runs. See the [pipeline guide and commands](<../docs/pipeline.md>).
No standalone calculation backend is invoked.

`run_Inverse_models.py --config configs/inverse_5p_example.json --output outputs/my_inverse`
fits or evaluates simulated/measured series through monthly 5P, OpenDSM billing,
OpenDSM hourly or OpenDSM daily backends. The pipeline also accepts `mode=inverse`, or optional
`analysis.enabled=true` after forward simulation. See the
[inverse-model guide](<../docs/inverse_models.md>) for contracts, isolated OpenDSM
setup, saved models, diagnostics and examples.

| Runner | Component | Main selector |
|---|---|---|
| `run_Dynamic_RC.py` | `Dynamic_RC` | `--model 5R1C` or `--model 7R2C` |
| `run_Monthly_SS.py` | `Monthly_SS` | semi-stationary monthly calculation |
| `run_Monthly_SS_simplified.py` | `Monthly_SS_simplified` | `--zone-mode sum`, `collapsed`, or `both` |
| `run_Monthly_SS_VBDD.py` | `Monthly_SS_VBDD` | `--solar direct` or `temperature_linear`; monthly or fixed utilisation |
| `run_Energy_carriers.py` | `Energy_carriers` | run one named solver or all four with `--engine` |

The supporting `run_Assessment.py` runner validates and aggregates externally
calculated LCC, LCA and MCI asset results. It may join annual operational results
from an `Energy_carriers` output directory, but it does not change any solver.

The supporting `run_Asset_quantities.py` resolves auto/direct asset quantities
before the external assessment step. It accepts a data catalogue, JSON or Excel
quantity inputs, optional shared project inputs and a new output directory.
It keeps asset inventories independent of thermal-solver selection.

The runners share configuration and input preprocessing. They keep distinct
thermal equations. When `--energy-config` is supplied to a thermal runner, its
thermal results also pass through `Energy_carriers`.

```powershell
python runners/run_Dynamic_RC.py --config configs/example_tabular.json --output outputs/Dynamic_RC --model 5R1C
python runners/run_Monthly_SS.py --config configs/example_tabular.json --output outputs/Monthly_SS
python runners/run_Monthly_SS_simplified.py --config configs/example_tabular.json --output outputs/Monthly_SS_simplified --zone-mode both
python runners/run_Monthly_SS_VBDD.py --config configs/example_tabular.json --output outputs/Monthly_SS_VBDD
python runners/run_Energy_carriers.py --config configs/example.json --energy-config configs/energy_example.json --engine all --output outputs/Energy_carriers
python runners/run_Assessment.py --asset-results configs/asset_results_example.csv --energy-results outputs/Energy_carriers --output outputs/Assessment
python runners/run_Asset_quantities.py --inputs configs/asset_quantities_example.json --catalogue configs/asset_catalogue.json --config configs/example.json --output outputs/asset_quantities
```

The same component names are available as selectors for the shared-energy
runner: `Dynamic_RC`, `Monthly_SS`, `Monthly_SS_simplified`, and
`Monthly_SS_VBDD`. The `all` selector runs all four thermal components through
`Energy_carriers`.

The cadastral input preprocessor is a separate utility, not a thermal solver:

```powershell
python runners/generate_cadastral_inputs.py --input data/raw/city.geojson --rules configs/city_archetype_rules.json --output data/processed/city/v001
```

See the [architecture diagram](<../docs/architecture.md>),
[shared carrier guide](<../docs/shared_energy_layer.md>),
[asset assessment integration](<../docs/assessment_integration.md>),
[workbook instructions](<../docs/workbook_instructions.md>) and
[data contract](<../docs/data_contracts.md>).

## Asset characterisation spreadsheets

`run_Asset_characterisation.py --inputs <workbook.xlsx> --output <new-directory>`
validates typed LCC/LCA/MCI tables and exports normalized tables plus complete
standalone input cases. Add `--quantities <resolved_asset_quantities.csv>` to reuse
matched quantities, or `--calculate` to call the existing standalone methods.
Incomplete input coverage exits 2. See [the workbook guide](<../docs/asset_characterisation.md>).

## Runners added in version 0.7.0

Each runner is the installed command of the second column, without installation.

| Runner | Command | Responsibility | Page |
|---|---|---|---|
| `run_Building_facts.py` | `dt-building-facts` | Reference areas, U-values and envelope conductance per building; no simulation | [building facts](<../docs/building_facts.md>) |
| `run_KPI.py` | `dt-kpi` | Catalogue-driven KPIs from completed exports; no solver is invoked | [KPI layer](<../docs/kpi_layer.md>) |
| `run_KPI_inputs.py` | `dt-kpi-inputs` | Compile the KPI input workbook to CSV | [KPI layer](<../docs/kpi_layer.md>) |
| `run_Methods.py` | `dt-methods` | List the calculation methods and their roles | [method registry](<../docs/method_registry.md>) |
| `run_Recipe.py` | `dt-recipe` | Facts, weather, energy, pipeline, inverse, calibrate, align and KPI stages in order from one file | [recipes](<../docs/recipes.md>) |
| `run_Weather_from_measured.py` | `dt-weather-from-measured` | Measured hourly weather CSV to an EPW, with the solar timing diagnostic | [measured weather](<../docs/measured_weather.md>) |
| `run_Align.py` | `dt-align` | Monthly alignment of a forward energy run with meters on the same boundary | [KPI layer](<../docs/kpi_layer.md>) |
| `run_Calibrate.py` | `dt-calibrate` | Calibration of global forward-model inputs against a meter, with a holdout | [calibration](<../docs/calibration.md>) |
| `run_Project_workbook.py` | `dt-project-workbook` | Compile a project workbook into the project inputs, or write one from a tabular project | [project workbook](<../docs/project_workbook.md>) |
