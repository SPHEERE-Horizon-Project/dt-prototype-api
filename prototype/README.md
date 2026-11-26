# DT-Prototype

Building thermal-demand modelling with Dynamic_RC (5R1C/7R2C), Monthly_SS,
Monthly_SS_simplified and Monthly_SS_VBDD, plus shared energy carriers,
input preparation, sequential studies, inverse analysis and asset assessment.

This compact source candidate is derived from the cleaned 11 November 2026
working prototype. Start with the [digital-twin software map](docs/architecture.md)
and [workflow diagrams](docs/workflows.md). For execution, use the
[modelling walkthrough](docs/parametric_sequential_runs.md) and
[solver-selection guide](docs/solver_selection.md).

The [critical review](docs/critical_review_20261111.md) explains structural
findings and verified efficiency changes. The [case-study rationale](docs/case_studies_and_tests.md)
distinguishes regression, model comparison and measured validation;
[extension and KPI design](docs/extensions_and_kpis.md) describes lean ways to add
solvers, input helpers and custom analysis. The implemented
[reusable workflow tools](docs/reusable_tools.md) add seeded paired study
generation, explicit KPI post-processing, coincident peak calculation and an
optional diagnostics policy.

**Version 0.7.0** ([release notes](docs/release_0_7_0.md)) adds catalogue-driven KPIs
(`dt-kpi`, 70 SPHEERE codes), building facts, measured-year weather
(`dt-weather-from-measured`), meter alignment and performance gap (`dt-align`),
calibration of global inputs against a meter (`dt-calibrate`), one-file recipes
(`dt-recipe`), a project workbook (`dt-project-workbook`), the OpenDSM daily backend and
the ASHRAE 140 BESTEST comparison. One calculation changed: the 5R1C heat capacity
(Dynamic_RC 5R1C and the monthly solvers) omits the surface resistances (ISO 13790 G.7)
and counts both faces of internal slabs (ISO 13786 Annex A); the 7R2C network is unchanged.

## Install and run

From this folder, using PowerShell and Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-main-verified.lock.txt -e '.[dev]'
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe runners/run_Preflight.py --config configs/pipeline_example.json --report outputs/preflight.json
.\.venv\Scripts\python.exe runners/run_Monthly_SS.py --config configs/example.json --output outputs/monthly_example
```

Stop after a nonzero exit code. Use a new output directory for each calculation.
The [installation guide](docs/installation.md) covers the separate optional
OpenDSM worker. Main forward modelling does not need OpenDSM.

## Validate changes

```powershell
.\.venv\Scripts\python.exe -m pytest -m 'not opendsm and not bestest' -q --junitxml=outputs/tests-main.xml
.\.venv\Scripts\python.exe scripts/check_test_evidence.py outputs/tests-main.xml
.\.venv\Scripts\python.exe scripts/verify_assessments.py --output outputs/assessment-checks.json
.\.venv\Scripts\python.exe -m dt_prototype.Monthly_SS_simplified.model3.test_model3
```

Tests marked `bestest` need the DRYCOLD weather file of ASHRAE Standard 140, which
is not stored in this repository. With the file, set `DT_BESTEST_WEATHER` to its
path and select `-m 'not opendsm and not bestest_full'`; the full BESTEST matrix is
`-m bestest_full` ([BESTEST validation](docs/bestest_validation.md),
[test selections](docs/sequential_validation.md)).

The supplied CI workflow also tests the isolated OpenDSM backend. Full-suite
testing needs the separate worker and must not silently skip backend checks.
The package record of 11 November 2026 is kept in
[reports/package_20261111](reports/package_20261111/README.md). Later review evidence and
its runtime scope are recorded in [validation status](docs/validation_status.md).

## Repository scope

| Location | Purpose |
|---|---|
| `src/` | Complete modelling implementation, schemas and embedded golden fixtures |
| `configs/`, `data/examples/` | Runnable examples, climate and input libraries |
| `runners/` | Explicit command-line entry points |
| `tests/` | Regression tests and small fixtures |
| `reports/shared_energy/` | Two monthly reference files required by inverse examples/tests |
| `standalone/` | LCC, LCA and Circularity calculators with their benchmark inputs |
| `docs/` | Current methods, input contracts and operating guidance |
| `spreadsheets/` | Verified monthly workbook companions: 18 workbooks in three editions (v0.7.0 current), unshaded and shaded |
| `scripts/`, `.github/` | Test/schema tools, independent checks and CI |

Environments, generated outputs, full hourly evidence,
old implementation reports, the supplied OpenDSM benchmark wrapper
and development Git history stay outside this source repository. The independent
calculators' small benchmark workbooks remain for their verification script.
See [minimal repository design](docs/github_repository.md) and
[optional evidence](docs/validation_archive.md).

## Before public distribution

This is a locally prepared candidate. Existing project notices identify missing
redistribution records for Monthly_SS_simplified, the semi-stationary snapshot and the example
weather file; the project copyright-holder field is also a placeholder.
Resolve the [publication checklist](docs/publication_readiness.md) before a public
upload. No repository or public upload has been created.

Software regression checks do not establish measured-building accuracy or
normative compliance. Use illustrative libraries/factors only after review.
Keep useful thermal demand, delivered energy and lifetime asset totals distinct.

Licensing and attribution: [LICENSE](LICENSE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

[Model naming and fresh workbook verification](docs/naming_and_workbook_review.md)
clarifies the simplified monthly name, verified cases and workbook freshness limits.

The [workbook companions](spreadsheets/README.md) and compact native Excel
verification records are included as model documentation. The current v0.7.0
edition (`spreadsheets/v0.7.0/`) was regenerated and verified for version 0.7.0 after
the 5R1C heat-capacity correction; the v0.6.0 and v0.5.1 editions remain as historical
verified baselines.

The [12 November engineering review](docs/review_20261112.md) repeats the full
test suite and checks the physics against the cited standards. Its deviations
are corrected in version 0.6.0 ([corrections record](docs/physics_corrections_20261112.md));
the [ISO 13786 / VDI 6007 methods note](docs/wall_dynamic_parameters.md) explains
the shared wall-dynamics implementation, including the 0.7.0 correction of the 5R1C
capacity. The verified v0.7.0 workbook edition is in
[spreadsheets/v0.7.0](spreadsheets/v0.7.0/README.md).

[October/current source comparison](docs/version_comparison_20261111.md)
separates input/workflow changes from calculation changes and explains package sizes.

## LCC/LCA/MCI asset input tables

Use the [blank characterisation template and worked example](docs/asset_characterisation.md)
for quantities, unit costs/service lives, LCA factors and MCI materials or component
scores. `run_Asset_characterisation.py` validates literal inputs, joins existing
resolved quantities when supplied, exports standalone cases and optionally runs
the unchanged calculators with `--calculate`. Missing project prices and factors
remain blank in the template; the example preserves labelled legacy benchmarks.
