# Install and choose the Python environment

This is the installation recipe for the [modelling walkthrough](<parametric_sequential_runs.md>)
and specialist guides. Commands below use PowerShell from the prototype root,
the folder containing `pyproject.toml`, `configs/` and `runners/`.

## Main environment: required for forward modelling

Use Python 3.12 and a writable checkout. The supplied full dependency lock
records the verified Windows x64 dependency set. Other platforms/version
combinations need separate qualification; see [validation status](<validation_status.md>).

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-main-verified.lock.txt -e '.[dev]'
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import dt_prototype; print(dt_prototype.__version__)"
.\.venv\Scripts\python.exe runners/run_Prepare.py --help
.\.venv\Scripts\python.exe runners/run_Study.py --help
```

If the Windows `py` launcher is unavailable, check `python --version` and use
`python -m venv .venv` only when that interpreter is Python 3.12. Installations
download dependencies unless they are already cached. A source archive does
not include an environment or an offline wheelhouse.

Stop after any nonzero `$LASTEXITCODE`. Success means `pip check` reports no
broken requirements, the package imports, and both help commands list their
arguments. No simulation has run yet.

The main environment supports forward modelling, the sequential runner, monthly
5P analysis and the installed main test tools. OpenDSM is not required for the
first model, the quick sequential check or the forward comparison matrix.
Return to [step 2 of the walkthrough](<parametric_sequential_runs.md#2-choose-the-modelling-task-and-required-inputs>).

## Use the same interpreter for every command

The walkthrough uses `.\.venv\Scripts\python.exe` explicitly; activation is
unnecessary. In specialist references, a command starting with `python` means
that same main interpreter. Activate `.venv` or replace the command prefix with
its explicit path. Never assume another open terminal is using the same Python.

An editable install connects this environment to `src/`. For an existing
environment that already has all dependencies, source execution is also possible:

```powershell
$env:PYTHONPATH='src'
```

This must be set in each new source-execution terminal. It does not install
missing dependencies. `requirements-verified.txt` is the older direct-package
pin list; the canonical recipe above uses `requirements-main-verified.lock.txt`
for the recorded dependency closure. Reinstall the editable package if new
installed commands such as `dt-study` have been added to package metadata.

## Optional isolated OpenDSM environment

Only OpenDSM billing/hourly/daily analysis and the complete backend/release tests
require this second environment:

```powershell
py -3.12 -m venv .venv-opendsm
.\.venv-opendsm\Scripts\python.exe -m pip install -r requirements-opendsm-verified.txt
.\.venv-opendsm\Scripts\python.exe -m pip check
$env:DT_OPENDSM_PYTHON=(Resolve-Path .\.venv-opendsm\Scripts\python.exe).Path
```

`DT_OPENDSM_PYTHON` selects the worker for tests. In an inverse configuration,
`opendsm_python` selects the worker interpreter for execution; the conventional
local worker directory is also supported. Keep OpenDSM out of the main pandas 3
environment: its verified worker uses a separate dependency set.

See [advanced forward/inverse workflows](<running_forward_and_inverse.md>),
[test tiers](<sequential_validation.md>) and [release/CI procedures](<release_and_ci.md>).
Other terminal sessions need their environment variables set again.

## Common startup problems

| Symptom | Check/action |
|---|---|
| `No module named dt_prototype` | Use the installed main interpreter, or set `PYTHONPATH=src` for source execution |
| Missing numpy/pandas/matplotlib/jsonschema | Finish the main dependency installation in that interpreter |
| Missing OpenDSM worker during full tests | Install/select the separate worker; do not interpret skipped backend tests as complete release evidence |
| Output already exists | Choose a new result directory; only the study runner supports `--resume` |
| Library key or file is missing | Check the selected library and paths relative to the owning JSON file; see [input contracts](<data_contracts.md>) |
| Detailed shading rejected for tables | Supply original GeoJSON coordinates, or use off/supplied factors |

Do not replace missing source data with zeros to bypass validation. Fix the
input or document an explicit modelling assumption before executing the study.

## Optional characterisation spreadsheet reader

Install `python -m pip install -e '.[asset-inputs]'` in the chosen project
environment to read the [LCC/LCA/MCI input workbooks](<asset_characterisation.md>).
This uses openpyxl for literal input reading. Reinstalling the editable package
also registers `dt-asset-characterisation`. Optional `--calculate` needs the
source checkout's independent `standalone/` tools; JSON case export is portable.
