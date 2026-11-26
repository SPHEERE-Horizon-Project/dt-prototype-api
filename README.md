# SPHEERE Digital Twin API

> [!NOTE]
> This codebase includes portions derived from and adapted from [EUReCA](https://github.com/BETALAB-team/EUReCA).

An HTTP API over the Digital Twin building-energy tools for heat demand, energy bought, CO2 and cost, life-cycle cost and impact, models learned from meter readings, and performance indicators. See the [OpenAPI document](DT-PROTOTYPE-OPENAPI.yaml) for every endpoint.

## Start

Install [Task](https://taskfile.dev/) and [uv](https://docs.astral.sh/uv/), then run:

```sh
task setup
task serve              # http://127.0.0.1:8000, docs at /docs
task example:monthly    # in another terminal; also dynamic, simplified, vbdd, energy
task test
```

## Docker

```sh
task compose:up
task compose:down
```

OpenDSM models in `/inverse` need a separate Python (pandas 2) from the API (pandas 3). To support OpenDSM, run `WITH_OPENDSM=true task compose:up`. Otherwise, OpenDSM requests return `503`. Locally, use `task setup:opendsm` to create `.venv-opendsm` and set `DT_OPENDSM_PYTHON` to its Python.

## How it works

- `prototype/` is the read-only Digital Twin API codebase.
- Each tool in `src/spheere_dt_api/tools/` runs a DT Prototype command independently, sharing helpers for input and execution.
- `src/spheere_dt_api/hooks.py` adjusts requests before staging and results after reading. Fixes to the Digital Twin API go here.
- Run files are stored in `inputs/<run_id>/` and `results/<run_id>/` under `DT_API_RUNS_ROOT`.
- Long runs (`/pipeline`, OpenDSM) use dedicated workers and return `202` responses.

| Setting                 | Default                             | Effect                                  |
| ----------------------- | ----------------------------------- | --------------------------------------- |
| `DT_API_RUNS_ROOT`      | `.runs`                             | Run storage                             |
| `DT_API_FAST_WORKERS`   | `4`                                 | Parallel runs in the fast lane          |
| `DT_API_SLOW_WORKERS`   | `1`                                 | Parallel runs in the slow lane          |
| `DT_API_TIMEOUT_<TOOL>` | per tool                            | Seconds before a run is stopped         |
| `DT_API_DISABLED_TOOLS` | none                                | Comma-separated tools that answer `503` |
| `DT_OPENDSM_PYTHON`     | `/opt/opendsm/bin/python` in Docker | OpenDSM environment                     |

Tools: `thermal`, `vbdd`, `energy`, `validate`, `footprints`, `quantities`, `assessment`, `lcc`, `lca`, `circularity`, `inverse`, `acceptance`, `pipeline`, `measured_weather`, `align`, `building_facts`, `kpi`.

## KPI workflows

- `POST /building-facts` takes the simulation project and weather. It exports net conditioned floor area and thermal envelope properties for the building and its zones.
- `POST /weather/from-measured` turns hourly station readings and a base EPW into `weather.epw`. Use its run ID in `weather_run_id` on `/runs/{method}/energy` or `/building-facts`.
- `POST /align` aligns a completed energy run with uploaded meter readings on the same monthly boundary.
- `POST /kpi` calls `dt-kpi` with the bundled SPHEERE catalogue. Refer to completed runs by ID and upload external inputs such as reference areas and project limits. The response includes KPI values and the coverage report, which identifies missing inputs. Use the same engine version for reference and alternative simulation runs.

For example, request `E1:imported_carriers` using a completed monthly energy run and a building-facts run from the same project. Send this JSON in the `settings` part of a multipart `POST /kpi` request.

```json
{
  "schema_version": "1.0",
  "select": ["E1:imported_carriers"],
  "sources": {
    "facts_run_id": "building_facts_a",
    "energy_runs": [{
      "result_run_id": "monthly_energy_a",
      "scenario_id": "baseline",
      "model": "Monthly_SS",
      "representations": ["native_single_zone"]
    }]
  }
}
```

Download generated files through `GET /runs/{run_id}/files/{path}`.

## Releases

The API and OpenAPI spec share one version, shown by `task version`. From `main`:

```sh
task release:patch  # or release:minor / release:major
git show
task release:push
```

GitHub Actions builds pull requests and publishes images on `main`, `v*` tags and manual runs:

```sh
docker run --rm -p 8000:8000 ghcr.io/spheere-horizon-project/dt-prototype-api:0.2.1
```

### Engine 0.7.0 in API 0.4.0

DT Prototype 0.7.0 incorporates solver corrections from 0.6.0 and a new 5R1C heat-capacity calculation. Repeating a simulation can change its heating, cooling and derived energy values. Existing API requests and saved result files retain their formats. See the [0.6.0 corrections](prototype/docs/physics_corrections_20261112.md) and [0.7.0 release notes](prototype/docs/release_0_7_0.md).

When updating a local checkout that built the earlier lowercase package on a case-insensitive filesystem, clear the generated `prototype/build` folder and run `uv sync --locked --extra dev --reinstall-package dt-prototype` to rebuild with the upstream package names.
