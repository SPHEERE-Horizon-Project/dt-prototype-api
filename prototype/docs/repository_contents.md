# Current repository layout

The current implementation retains dated validation evidence alongside the
accepted physical baseline. The user keeps a separate backup of the pre-cleanup
folder; subsequent inverse and assessment work has added supporting modules.

| Location | Retained purpose |
|---|---|
| `src/dt_prototype/` | Five main components, shared inputs, preparation/study layer, supporting Assessment/Inverse_models and pipeline dispatch |
| `configs/`, `data/examples/` | Versioned runnable input fixtures |
| `templates/case_study/CASE_ID/` | Case-study template (bridge calibration, two years of monthly meter data, reference year); copy it outside the repository per building. Workflow: [case-study workflow](case_study_workflow.md) (25 November 2026) |
| `runners/` | Preparation/study, thermal, energy, assessment, quantity, inverse, pipeline and cadastral launchers |
| `tests/`, standalone module `tests/` | Current regression suite; latest evidence is indexed in [validation status](<validation_status.md>) |
| `spreadsheets/` | `Monthly_SS`, `Monthly_SS_simplified` and `Monthly_SS_VBDD` energy workbooks: current v0.7.0 edition in `v0.7.0/`, historical v0.6.0 edition in `v0.6.0/` and v0.5.1 edition in the folder root and `shading_20261105/` |
| `scripts/workbook_edition/` | Regenerate, write and audit a new verified workbook edition from the Python source |
| `reports/shared_energy/` | Frozen historical five-building baseline; preserve its original source identity |
| `reports/workbooks/` | Native Excel numeric/preservation evidence |
| `reports/reliability_improvements_20261023/` | Dated October reliability improvements and validation evidence |
| `reports/reliability_review_20261022/` | Previous review and its original reproduction evidence |
| `src/dt_prototype/schemas/v1/` | Versioned structural input contracts (including `recipe.schema.json`, 0.7.0) |
| `src/dt_prototype/postprocessing/` | KPI layer (0.7.0): catalogue rules, comfort, M&V, alignment, TM52, KPI input workbook |
| `configs/kpi_catalogue.csv`, `configs/*template*.json`, `configs/recipe_example.json` | KPI catalogue and 0.7.0 templates and examples |
| `data/examples/KPI_inputs.xlsx`, `data/examples/Project_inputs.xlsx` | KPI input and project workbooks (0.7.0) |
| `scripts/validation/`, `scripts/investigations/` | Oracle fixtures (PMV, Student t) and the 5R1C capacity investigation (not imported by the package) |
| `reports/wp*_20261115/`, `reports/bestest_20261114/` | Evidence of the 0.7.0 work packages and of the BESTEST comparison |
| `reports/case_template_dryrun_20261118/`, `reports/case_template_bridge_dryrun_20261119/` | Synthetic dry runs of the case-study template (signature route, then bridge); moved into the repository on 25 November 2026 |
| `.github/workflows/`, `requirements-main-verified.lock.txt` | Separate CI jobs and verified main runtime closure |
| `reports/sequential_20261109/` | November zoning/sequential test evidence and numerical-results index |
| `reports/footprints_20261109/` | Current footprint/full-suite evidence, retained annual/monthly values and detailed numerical-result links |
| Other dated `reports/` folders | Historical implementation/validation evidence tied to its original source state |
| `docs/` | Current architecture, contracts, methods and development guidance |
| `scripts/` | Release/reproduction verification, schema generation, environment capture and source ZIP builder |
| `standalone/` | Independent LCC/LCA/Circularity calculators and the preserved supplied OpenDSM benchmark; the pipeline does not execute them |
| `src/dt_prototype/Monthly_SS_simplified/model3/reference_outputs/` | Immutable embedded Monthly_SS_simplified golden results |

Generated `outputs/`, virtual environments and caches may exist locally and are
ignored by version control. They are not portable input fixtures. Current
sequential numerical CSVs are in local `outputs/study_*` directories and linked
from [the numerical index — optional archive](validation_archive.md).
When sharing evidence, explicitly retain those generated results and their
manifests; a source ZIP does not automatically include ignored outputs. The fillable
quantity workbook is retained under `data/examples/Asset_quantity_inputs.xlsx`.
Create new user runs under `outputs/`; keep accepted `reports/` evidence immutable.
New dated review folders record new validation rather than replacing old records.

The cleanup removed superseded Monthly_SS_VBDD runs, the pilot energy run, old migration
audits, scripts requiring deleted September outputs, compiled caches, workbook
previews/authored intermediates and the original thermal-only workbook copies.
The final workbooks already contain the preserved thermal calculation sheets.
See [cleanup record — optional archive](validation_archive.md) for the classification and verification.

## Asset characterisation additions — 11 November 2026

The template and worked example are under `data/examples/Asset_characterisation_*.xlsx`.
`runners/run_Asset_characterisation.py` and the `Assessment/characterisation*`
modules validate/export them and optionally call the independent calculators.
The [input guide](<asset_characterisation.md>) documents fields, units and pipeline
boundaries; the corresponding tests are under `tests/Assessment/`. No numerical
solver or standalone valuation equation changed for this input feature.
