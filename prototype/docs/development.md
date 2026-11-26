# Development and web integration

For structural changes, start with [architecture](architecture.md),
[extension/KPI boundaries](extensions_and_kpis.md) and
[case-study rationale](case_studies_and_tests.md). The
[critical review](critical_review_20261111.md) prioritises remaining work.

The new [single-run preparation and sequential study layer](<parametric_sequential_runs.md>)
has [dedicated zoning, provenance and comparison tests](<sequential_validation.md>).
Keep legacy automatic zoning fixtures separate from explicit 1/2/3-zone cases.
Route parity compares each method with itself; cross-method differences require
their narrower physical/algebraic interpretation. `configs/study_example.json`
provides an executable ordered comparison matrix and a single run log.

Use the [main walkthrough](<parametric_sequential_runs.md>) for first use,
[solver selection](<solver_selection.md>) for forward/inverse comparison choices,
and the [advanced reference](<running_forward_and_inverse.md>) for specialist commands.
[Validation status](<validation_status.md>) owns the latest recorded evidence;
dated reliability reviews describe their original source states.

## Development environment

Follow the canonical [installation recipe](<installation.md>), including the
optional worker when changing/testing OpenDSM. Use the same main interpreter
for all commands. [Release/CI](<release_and_ci.md>) also documents source-only
execution and separate main/worker CI jobs. Record interpreter and resolved
dependency versions with release evidence.

If you explicitly set pytest `--basetemp`, use a new disposable path whose
parent exists: pytest deletes an existing directory supplied through that
option. Do not point it at completed results or source data. `.gitignore`
excludes environments, caches, generated runs and private measured inputs.
Retain LICENSE and THIRD_PARTY_NOTICES.md in source releases.

## Responsibilities and change boundaries

| Area | Owns | Required verification when changed |
|---|---|---|
| `common/project.py`, `common/input_validation.py` | Versioned shared configuration | Invalid values fail before computation; both geometry routes remain equivalent |
| `common/solvers.py` | Static forward solver capabilities and comparison selections | Existing model names/order, CLI choices and generated schema agreement |
| `common/preprocessing/` | Geometry, schedules, weather and material/system libraries | Units, calendar alignment, serialisation and known reference inputs |
| `Dynamic_RC/` | 5R1C/7R2C time integration and systems | Both networks, ideal/plant cases, signs, latent/system balances and annual energy |
| `Monthly_SS/` | Monthly semi-stationary balance | Five-building monthly regression and limiting cases |
| `Monthly_SS_simplified/mapping/` | Conversion into simplified inputs | Conductance/gain preservation and explicit approximation warnings |
| `Monthly_SS_simplified/model3/` | Preserved independent simplified model | Byte-for-byte golden CSV regeneration; document any intentional baseline change |
| `Monthly_SS_simplified/five_parameter.py` | Independent energy-signature regression | Synthetic recovery, bounds, held-out validation, excluded data and source identity |
| `Monthly_SS_VBDD/` | Monthly loss/gain moments, variable bases, solar surrogates and collapse | QSS algebraic equivalence, independent-zone/collapse conservation, fixed/linear variants and 5P power diagnostics |
| `Energy_carriers/` | Shared systems, carriers, renewables and impacts | Analytical balances, curve/domain validation, dynamic/monthly aggregation, five-building comparison and source/input audit |
| `Assessment/` | External asset results, explicit sizing, aggregation and operational joins | Missing/invalid data, exact identities, consistent study/price bases, duplicate detection, MCI mass weighting and source provenance |
| `Inverse_models/` | Interval/meter contracts, 5P facade, isolated OpenDSM worker, saved models and common reporting | Holdout leakage, calendar/quality checks, model identity, worker failures, reload equivalence and real-library tests |
| `preparation.py`, `study.py` | Compact recipes, explicit zoning preparation, ordered jobs and verified resume | Zoning/shape/route parity (including `tests/test_parametric_shapes.py`), strict CSV/options, private snapshots, failures/retries, fingerprints and comparisons |
| `pipeline.py` | Forward/reuse/inverse dispatch and optional stages | Default behavior, disabled inputs, preflight, partial status and preservation of completed stages |
| `scripts/sample_study.py`, `scripts/postprocess_energy.py` | Explicit sampled designs and post-processing of completed energy exports | Paired draws, constraints, source preservation, complete model/area coverage, analytic KPI values and provenance |
| `standalone/` | Standalone LCC, LCA and Circularity calculations | Source benchmark equivalence, missing factors/zero quantities, rate domains, sizing, MCI identity and CLI exports |
| `spreadsheets/`, `reports/workbooks/` | Final monthly formula companions and evidence | Workbook hashes, cached PASS states, retained native Excel numeric/perturbation/error evidence |
| `cli.py`, `Monthly_SS_simplified/` reporting | Run orchestration and output contracts | Failure isolation, manifest status, safe paths and output units/identity |

Do not modify reference outputs merely to make a failing test pass. First
decide whether the failure is an implementation defect, an input correction,
or an intentional change in physical assumptions. Record that decision and
its numerical effect. Keep useful thermal demand and delivered carrier energy
as separate quantities throughout comparisons and inverse modelling.

The current spreadsheet workflow is in [workbook instructions](<workbook_instructions.md>).
The cleaned release keeps the final workbooks and their complete native Excel
evidence, without construction previews or source-workbook copies. Changes to
solver/energy code require a fresh shared-energy reference run before refreshing
frozen workbook expectations; documentation-only changes do not alter solver hashes.

## Validate a new dataset

Follow [the dataset tutorial](<input_dataset_tutorial.md>) and
[the supported input contract](<data_contracts.md>). Preserve received data and
create a new processed dataset version for changes. The examples are regression
fixtures and should remain unchanged.

A preflight can load configuration and preprocess inputs without solving:

```python
from dt_prototype.common.project import ProjectInputs

project = ProjectInputs.load('configs/example_tabular.json')
district = project.preprocess()
print(district.building_names)
print(project.hashes())
```

This catches structural errors and unsupported controls. Review areas, volumes,
surface orientation, zoning, schedule units and envelope assignments against
their sources as well. A plausible number can still describe the wrong building.
Preprocessing errors currently stop the whole district; solver errors are
isolated per building by the common CLI.

## Run verification and inspect its outcome

Use [sequential validation](<sequential_validation.md>) for targeted tests, main
and complete-backend pytest commands, independent Monthly_SS_simplified checks and modelling
matrices. Run the tests owning the changed behaviour first. Full release
evidence needs the OpenDSM worker, the DRYCOLD weather file of the BESTEST tests
(`DT_BESTEST_WEATHER`) and zero skipped tests. Tests that need an absent runtime or
file are deselected by marker (`opendsm`, `bestest`, `bestest_full`), never skipped;
the selections are listed in [sequential validation](<sequential_validation.md>).
Test collection is configured to include the standalone assessment suites.

For fresh baseline generation, JUnit attachment and release auditing, follow
[release/CI](<release_and_ci.md>). Read the actual JUnit record count; do not copy
a count from an earlier release. A clean software test run and successful
same-method route checks do not imply equality with a historical physical
baseline or measured-building accuracy.

`verify_reproduction.py` checks all retained CSVs, including compressed interval
tables, exact categories and numerical tolerance. It maps only known historical
folder names, rejects collisions and aligns portfolio identities. Its
`--allow-code-changes` flag discloses source drift without relaxing result
checks. The frozen shared-energy baseline currently has disclosed inventory
and humidity/latent diagnostic differences; consult [validation status](<validation_status.md>).
Do not present this strict historical check as an expected-green command.

`python scripts/verify_assessments.py` checks standalone Python against source
benchmarks and saved LCC/LCA workbook outputs; it does not automate Excel.

### Spreadsheet verification

The three final workbooks evaluate the Monthly_SS, simplified and VBDD monthly
sensible balances through shared systems/carriers/renewables. They neither
parse EPWs nor implement inverse fitting. Sum and collapsed representations are
alternatives. [Workbook instructions](<workbook_instructions.md>) describe their
scope and retained native Excel evidence.

The retained [workbook verification records](../reports/workbooks/workbook_validation.md)
describe hash, cached-value and native Excel checks at their recorded source
state. The historical `verify_release.py` is not included in this source package.
Formula or numerical-baseline changes require fresh native Excel validation and
versioned evidence. Documentation-only changes do not require solver reruns or
workbook recalculation.

## Maintain documentation ownership

Keep one authoritative location for each changing instruction:

| Topic | Owner |
|---|---|
| Software boundaries and interfaces | [Architecture](architecture.md) |
| Current and proposed workflow diagrams | [Workflows](workflows.md) |
| Why cases/tests exist | [Case-study rationale](case_studies_and_tests.md) |
| Solver extensions and custom KPI design | [Extensions and KPIs](extensions_and_kpis.md) |
| Environments/interpreter | [Installation](<installation.md>) |
| First model and sequential worked examples | [Modelling walkthrough](<parametric_sequential_runs.md>) |
| Forward/inverse choice and comparison expectations | [Solver selection](<solver_selection.md>) |
| Terms and file roles | [Glossary](<modelling_glossary.md>) |
| Test selection | [Sequential validation](<sequential_validation.md>) |
| Latest recorded status/counts/numerical evidence | [Validation status](<validation_status.md>) |
| Configuration semantics | [Input contracts](<data_contracts.md>), setup/study reference in the walkthrough |

Link specialist pages to these owners instead of copying installation recipes
or test counts. Date new validation evidence, keep historical reports immutable,
check local links/anchors, and exercise changed runnable examples in fresh
scratch outputs. Label placeholders and partial JSON fragments. Source release
packaging must include new documentation files because it includes tracked files
only.

## Web-platform boundary

The current package has no HTTP service, authentication, upload handling, task
queue or browser interface. The computation layer can be integrated behind
those components. Keep engine selection explicit and use one schema/form for
common inputs; expose engine-specific options only where they apply.

For the next iteration:

1. Add a versioned request schema at the service boundary. Translate uploaded
   dataset IDs into server-managed paths. `ProjectInputs` currently accepts
   local filesystem paths and is not an upload authorization boundary.
2. Run simulations in separate worker processes with an isolated run directory.
   Keep CPU work off the HTTP request loop. Do not share mutable preprocessed
   objects across simultaneous jobs without testing that execution path.
3. Generate run identifiers on the server; bound dataset size, number of steps
   and inverse grid size. New output names prevent direct identifier path
   traversal but do not provide filesystem isolation or resource limits.
4. Return run status, failed building IDs and warnings. Use the manifest's
   `building_outputs` mapping rather than reconstructing detail filenames.
   Distinguish a partial portfolio from a complete one and a reviewed 5P fit
   from measured-data validation.
5. Benchmark representative 10/100/1,000-building datasets before introducing
   parallel execution or persistent preprocessing caches. Cache keys need
   input hashes, schema/code versions, calendar, timestep and azimuth settings.

Physical work remains separate: measured-data validation, independent solar
benchmarks, warm-up sensitivity, inter-zone coupling, ground modelling and
leap-year support. See [known findings](<code_findings.md>) for retained model
limitations. Scientific model changes should have their own evidence and review.

## Characterisation input maintenance

`Assessment/characterisation_schema.py` owns the human table headings, fields and
units; `characterisation.py` owns literal reading, dimensional joins and exports.
The optional calculation path delegates to unchanged standalone model files.
`tests/Assessment/test_characterisation.py` verifies source-benchmark equivalence
and rejects malformed/mismatched inputs. Keep formulas out of editable input
cells, preserve text IDs, distinguish missing/zero and leave old benchmarks and
thermal workbooks unchanged. See [the input guide](<asset_characterisation.md>).
