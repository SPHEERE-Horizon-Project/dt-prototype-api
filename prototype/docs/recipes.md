# Recipes: several steps in one command

A recipe runs building facts, forward simulations, pipelines, inverse fits and KPIs in order,
each through the same command a person would type, and records what happened in one manifest.
It adds no calculation of its own: every stage's output equals the output of its command run
by hand on the same files (tested in `tests/test_recipe.py`).

```bash
dt-recipe --config configs/recipe_example.json --output outputs/my_recipe_run
```

(`runners/run_Recipe.py` is the same command without installation.) The output folder must be
new. Exit code 0 when every enabled stage completed, 1 otherwise.

## Recipe file (schema 1.0)

```json
{
  "schema_version": "1.0",
  "recipe_id": "forward_inverse_kpi_example",
  "description": "optional text",
  "stages": [
    {"id": "facts", "type": "facts", "config": "example.json"},
    {"id": "forward", "type": "energy", "config": "example.json", "energy_config": "energy_example.json",
     "engine": "Monthly_SS", "diagnostics": "core"},
    {"id": "fit", "type": "inverse", "config": "inverse_recipe_example.json",
     "bind": {"source.results": "@forward"}},
    {"id": "kpi", "type": "kpi", "settings": "kpi_settings_recipe_example.json",
     "bind": {"sources.facts": "@facts/building_facts.csv",
              "sources.energy_runs.0.results": "@forward",
              "sources.inverse_runs.0.results": "@fit"}}
  ]
}
```

Paths are relative to the recipe file. Unknown fields, duplicate JSON keys and duplicate stage
ids are refused. The JSON Schema is `src/dt_prototype/schemas/v1/recipe.schema.json`; the
checks that need more than structure (references, bind fields, files) are in
`src/dt_prototype/recipe.py`.

| type | fields (optional in brackets) | runs |
|---|---|---|
| `facts` | `config` (project JSON) | `dt-building-facts` |
| `weather` | `config` (measured-weather JSON) | `dt-weather-from-measured` (WP10) |
| `energy` | `config`, `energy_config`, [`engine`, `model`, `diagnostics`, `bind`] | `dt-energy-carriers` (same choices; `model` only with `engine: Dynamic_RC`) |
| `pipeline` | `config` (pipeline JSON) | `dt-pipeline`, on the file exactly as it is |
| `inverse` | `config` (inverse JSON), [`bind`] | `dt-inverse-models` |
| `calibrate` | `config` (calibration JSON), [`bind`] | `dt-calibrate` (WP12) |
| `align` | `config` (alignment JSON), [`bind`] | `dt-align` (WP10) |
| `kpi` | `settings` (KPI settings JSON), [`bind`] | `dt-kpi` |

Every stage also accepts `enabled` (true/false, default true) and `description`. Stage ids
follow the run-identifier rule (letters, digits, `_`, `-`, at most 64 characters); each stage
writes into `<output>/<id>/`.

## Linking stages: `bind`

`bind` sets fields of an inverse configuration, alignment configuration, KPI settings file or
(energy stages) project configuration before the tool runs. The
key is a dotted field name, with list items by position (`sources.energy_runs.0.results`).
The value is either a plain JSON value or a reference:

- `"@forward"`: the output folder of stage `forward`;
- `"@facts/building_facts.csv"`: a file inside that folder.

A reference must name a stage that comes **earlier** and is **enabled**, and must stay inside
that stage's folder. The parent of each bound field must exist in the file (a misspelt or
missing list item is refused before anything runs); the last part may be a field the file
does not yet have, and the tool's own strict checks then apply to it.

The recipe never changes the files it is given. For `inverse` and `kpi` stages it writes a
copy into `<output>/_recipe/<id>.json`, with the file's relative paths made absolute (against
the file's own folder, as the tool would read them) and the bindings applied, and runs the
tool on that copy. Paths made absolute:

- KPI settings: `catalogue`, `targets`, `sources.facts`, `sources.reference_areas`,
  `sources.recorded`, `sources.sensors`, `sources.energy_runs[].results`,
  `sources.inverse_runs[].results`, `sources.assessment.results`, `comfort.weather_epw`;
- inverse configuration: `source.observations`, `source.weather`, `source.results`,
  `source.project_config`, `model_dir`, `opendsm_python`;
- alignment configuration: `energy_run.results`, `measured.observations`;
- calibration configuration: `setup`, `measured.observations`; for the bridge method also
  `periods[].weather.epw`, `periods[].weather.monthly_mean_csv`, `bridge.inverse_artifact`,
  `bridge.reference_check` (or its `predictions`) and `bridge.submeters.observations`;
- project configuration of an energy stage with `bind`: `inputs.geometry`,
  `inputs.weather_epw`, `inputs.envelopes`, `inputs.schedules`, `inputs.systems`,
  `shading.factors_file`; KPI settings also `sources.alignments[].results`.

Inverse, calibrate, align and KPI stages always run on the resolved copy. An energy stage runs on
its copy only when it has `bind` (for example `{"inputs.weather_epw":
"@weather/weather.epw"}` to simulate a measured year); without `bind` it runs on the
original file. `facts`, `weather` and `pipeline` stages take no bindings. An inverse
stage of type `energy_run` checks the project hashes of the run, so it must name the same
project configuration the energy stage ran on: with a bound energy stage that is the copy
in `_recipe/`, which a reference cannot name in this version; use an energy stage without
`bind` there.

## Manifest and failure rule

`<output>/manifest.json` records the tool version, the recipe path and SHA-256, the command,
start and end times, and per stage: `status`, folder, the stage tool's own status and the
SHA-256 of its manifest (`postprocessing.json` for KPI stages), the resolved configuration and
its SHA-256, the last 4000 characters of what the tool printed, and the error if any.

| status | meaning |
|---|---|
| `complete` | the tool returned without error and its own manifest says `complete` |
| `failed` | the tool raised, exited non-zero, or its manifest says anything other than `complete` (an inverse run that ends `partial` counts as failed) |
| `skipped` | `enabled: false` |
| `not_run` | an earlier stage failed |

After a failure the later stages do not run; the folders of completed stages are kept as they
are. Not in this version: loops, parallel stages, resuming a failed recipe, stage types other
than those above.
