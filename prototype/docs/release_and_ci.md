# Reproducible validation, version tracking and source releases

Version **0.5.1** introduced reliability tools and a scoped OpenDSM compatibility fix.
This source candidate is not a Git repository (it has no `.git` folder), and no remote
repository or upload was created. In the repository, track changes, input libraries,
test fixtures and accepted reports; `.gitignore` excludes virtual environments, generated
`outputs/`, `node_modules/` and `data/private/`. `.gitattributes` preserves exact bytes across checkouts because
input and result manifests use SHA-256 hashes. Keep private data untracked.

For normal modelling, use [installation](<installation.md>) and the
[walkthrough](<parametric_sequential_runs.md>). This page is the specialist source
release/CI procedure. [Validation status](<validation_status.md>) identifies newer
evidence and differences from historical baselines.

## Supported and unverified environments

The following matrix records the October reliability qualification; it does
not claim a fresh installation test for every subsequent documentation update.

| Environment | Status |
| --- | --- |
| Windows 11 x64, CPython 3.12.10, recorded main/worker dependencies | Locally verified environment |
| Windows Server 2022 x64, CPython 3.12.10 | Configured CI target; remote CI execution requires a hosted repository |
| Linux/macOS, other Python versions or dependency combinations | Not qualified by this release; run the full evidence procedure before adoption |

`requires-python` in package metadata describes an installation range, not a
tested platform matrix. Do not mix the main pandas 3 environment with the
OpenDSM pandas 2 environment. Runtime versions and the installed dependency
closures are recorded in the [implementation evidence directory — optional archive](validation_archive.md).
The main lock captures 26 packages; the worker freeze remains unchanged.

## Portable source-checkout recipe

Extract the source ZIP to a short, writable directory or clone the repository.
Run from its root. Source execution avoids a dependency on editable-install
build tools. No environment activation is required:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-main-verified.lock.txt
.\.venv\Scripts\python.exe -m pip check
py -3.12 -m venv .venv-opendsm
.\.venv-opendsm\Scripts\python.exe -m pip install -r requirements-opendsm-verified.txt
.\.venv-opendsm\Scripts\python.exe -m pip check
$env:PYTHONPATH='src'
$env:DT_OPENDSM_PYTHON=(Resolve-Path .\.venv-opendsm\Scripts\python.exe).Path
$env:DT_BESTEST_WEATHER=(Resolve-Path '<folder>\DRYCOLDTMY.epw').Path
.\.venv\Scripts\python.exe runners/run_Preflight.py --config configs/pipeline_example.json
.\.venv\Scripts\python.exe -m pytest -q --junitxml=outputs/release_tests.xml
.\.venv\Scripts\python.exe scripts/check_test_evidence.py outputs/release_tests.xml
```

Check `$LASTEXITCODE` after each command; stop if it is nonzero. A plain `pytest`
run selects every test, including the full BESTEST matrix (marker `bestest_full`, 3
to 7 minutes). It needs the OpenDSM worker and the DRYCOLD weather file of ASHRAE
Standard 140, which is not stored in the repository ([BESTEST
validation](<bestest_validation.md>)); without either, the tests that need it fail.
The selections for machines without them are in
[sequential validation](<sequential_validation.md>). For inverse
runs, set `opendsm_python` in the configuration; `DT_OPENDSM_PYTHON` selects the
runtime for the **tests**. Fresh dependency download/install requires network
access. Locks record the verified versions, not an included offline wheelhouse.
The source ZIP contains no virtual environment and is not a standalone executable.

## Fresh numerical baseline and release checks

Run the selected [sequential modelling matrices](<sequential_validation.md>)
separately from software tests. The release checks of version 0.7.0 used the
five-building example project and the tools below, all in this repository. After
the successful complete-backend pytest run above, use fresh destinations:

```powershell
.\.venv\Scripts\python.exe runners/run_Energy_carriers.py --config configs/example.json --energy-config configs/energy_example.json --engine all --output outputs/release_energy
.\.venv\Scripts\python.exe scripts/compare_runs.py --reference <recorded all-engine run> --candidate outputs/release_energy --output outputs/release_compare.json
.\.venv\Scripts\python.exe runners/run_Building_facts.py --config configs/example.json --output outputs/facts_example
.\.venv\Scripts\python.exe runners/run_Energy_carriers.py --config configs/example.json --energy-config configs/energy_example.json --engine Monthly_SS --diagnostics core --output outputs/energy_example
.\.venv\Scripts\python.exe runners/run_KPI.py --settings configs/kpi_settings_example.json --output outputs/kpis_example
.\.venv\Scripts\python.exe scripts/verify_kpis.py --settings configs/kpi_settings_example.json --kpis outputs/kpis_example --output outputs/kpis_example_check.json
.\.venv\Scripts\python.exe scripts/verify_assessments.py --output outputs/assessment-checks.json
.\.venv\Scripts\python.exe -m dt_prototype.Monthly_SS_simplified.model3.test_model3
```

Stop on each nonzero exit code. The reference of `compare_runs.py` is the same
all-engine run made with the last accepted source state (for 0.7.0,
`outputs/wp17b/energy_all`, made by the commands in
`reports/wp17b_5r1c_capacity_20261115/README.md`; produce it again from the backup of
that state if `outputs/` was cleared). Every table must be byte-identical, unless the
release changes a calculation on purpose: then the changed tables must be exactly
those the change explains, as in the WP17b evidence. `verify_kpis.py` recomputes the
calculated KPIs by a second path, `verify_assessments.py` checks the standalone
calculators against their benchmarks and the last command checks that the preserved
Monthly_SS_simplified golden outputs regenerate unchanged. None of them recalculates Excel or establishes
measured accuracy. The per-file hashes of a release are written by the archive
builder below (`SOURCE_RELEASE_MANIFEST.json`).

The earlier procedure used `scripts/audit_shared_energy_delivery.py` and
`scripts/verify_release.py`; both are not in this repository.

Historical reproduction is a separate diagnostic. For example,
`verify_reproduction.py --reference reports/shared_energy --candidate outputs/release_energy --allow-code-changes`
discloses source changes and compares retained tables; it does not accept
changed values merely because code changed. This strict check currently has
known differences described in [validation status](<validation_status.md>), and
must not be labelled passing without examining its outcome. Preserve historical
manifests and references instead of rebinding their source hashes.

## CI jobs

[validation.yml](<../.github/workflows/validation.yml>) defines two independent
jobs on push, pull request and manual dispatch:

- **main:** installs the main lock, checks dependencies, executes all tests
  except those marked `opendsm` or `bestest` (the DRYCOLD weather file is not in
  the repository), and validates the example forward inputs.
- **opendsm:** installs both isolated environments and executes the real backend
  tests, including the former zero-coefficient failure and saved-model reload.

Both jobs retain JUnit artifacts and use `check_test_evidence.py` to reject
empty runs, failures, errors and skips. A missing optional worker therefore
cannot silently pass a full validation job. Running the complete suite locally
also requires zero skips for release acceptance. CI is configured but cannot
run remotely until the repository is placed on an authorized host.
The workflow follows the [GitHub Python CI documentation](https://docs.github.com/en/actions/tutorials/build-and-test-code/python).

## Create an inspectable release archive

The builder needs a Git repository. Review and commit the intended files first. The builder rejects modified tracked
files, tracked generated/private folders and symlinks, and does not overwrite an
existing archive:

```powershell
git status --short
# Review, stage and commit the intended release using your own Git identity.
python scripts/build_source_release.py --output outputs/releases/dt-prototype-0.7.0.zip
```

Only tracked files enter the ZIP. The archive includes a
`SOURCE_RELEASE_MANIFEST.json` with commit ID and per-file hashes; the sidecar
`.verification.json` records the archive hash and size. Every stored file is
read back and verified. This establishes byte integrity, not a substitute for
test evidence or an authenticated signature. Inspect untracked files before
packaging so that required new files are not accidentally omitted.

## Architecture (editable Mermaid source)

```mermaid
flowchart TD
    C[Versioned project or inverse configuration] --> P[run_Preflight.py]
    P --> J[Local schemas and existing semantic readers]
    P --> R[Consolidated readiness report]
    C --> F[run_Pipeline.py or component runners]
    F --> T[Unchanged thermal and carrier calculations]
    F --> I[Inverse_models]
    I --> W[Isolated OpenDSM worker with scoped metrics compatibility]
    I --> V[run_Measured_validation.py]
    V --> H[Explicit holdout policy and snapshot checks]
    G[Tracked source and fixtures] --> Q[Main and OpenDSM CI jobs]
    Q --> E[JUnit and regression evidence]
    G --> Z[Source ZIP with commit and byte hashes]
```

Preflight, execution, empirical acceptance and release packaging are separate
operations. Sequential forward portfolio orchestration is now supported by
the [study layer](<parametric_sequential_runs.md>). Calibration of global inputs
against a meter is a separate command (`dt-calibrate`, [calibration](<calibration.md>)).
Pooled inverse models, inverse study-CSV jobs and parallel execution remain outside
that layer.
