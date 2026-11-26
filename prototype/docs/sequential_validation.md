# Selecting and executing comparison tests

The [case-study rationale](case_studies_and_tests.md) explains why the original
buildings and synthetic/parametric cases are retained and what each can prove.

Continue here after [step 8 of the modelling walkthrough](<parametric_sequential_runs.md#8-choose-the-appropriate-sequential-check-or-software-test>).
This page owns test selection and interpretation. [Installation](<installation.md>)
owns environments; [validation status](<validation_status.md>) owns current counts,
dated evidence, historical differences and numerical-result links.

There are four different questions. A useful test states which one it answers:

| Question | Correct expectation |
|---|---|
| Same case/method through GeoJSON and tabular? | Matching identities and equal numerical outputs within declared tolerance |
| Same case through different thermal methods? | Explain/report differences; do not require universal equality |
| One, two or three zones for the same building? | Conserve physical geometry and represented interface mass; demands can differ |
| Repeated/resumed sequential execution? | Preserve input/options identity and completed bytes; safely isolate failures/retries |

Matching input interfaces do not make 5R1C, 7R2C, Monthly_SS, simplified balance,
collapsed representations and fixed/linear VBDD variants mathematically identical.
Monthly_SS and direct, monthly-balance VBDD on native independent zone sums have
a narrower algebraic equivalence that is tested separately. Dynamic temperature
profiles, monthly mean conversion efficiencies and PV matching can differ for
sound reasons. A collapsed model is not a substitute for a native zone sum.

## Existing coverage audited before implementation

The retained implementation report records the pre-change and final suite
counts for its source states. The matrix below describes what each existing
suite checks; it is not a new test execution record.

| Existing suite | What it establishes |
|---|---|
| `tests/test_tabular_inputs.py` | Five-building geometry parity; monthly equality; selected dynamic 5R1C and simplified CLI input-route checks |
| `tests/test_tabular_moisture.py` | Per-zone annual sensible/latent route parity across the supplied five buildings and supported moisture calculation paths |
| `tests/test_shared_inputs.py` | Shared preprocessing/entry-point consistency |
| `tests/Monthly_SS/test_five_case_regression.py` | Historical five-building monthly regression |
| `tests/Monthly_SS_simplified/` | Mapping, solver adapters, limiting cases, imported baselines and explicit comparison boundaries |
| `tests/Monthly_SS_VBDD/test_vbdd.py` | QSS/direct-VBDD balance identities, conservation, fixed/linear variants and physics/signature checks |
| `tests/Energy_carriers/` | Analytical carrier/service/meter balances and adapter boundary checks |
| `tests/test_shading.py`, `tests/test_adiabatic_boundaries.py`, `tests/test_moisture.py` | Scientific limiting cases and geometry/latent/boundary invariants |
| `tests/Assessment/` | Quantity modes, explicit inventory, external assessment aggregation and pipeline provenance |
| `tests/test_reproduction_checks.py`, `scripts/verify_reproduction.py` | Saved-result identity/category and numerical comparison; historical source drift must be declared |

The suite also includes inverse and standalone assessment tests. The isolated
OpenDSM backend is an independent runtime requirement for a complete release
run; a missing/skipped backend must not be reported as full test success.
The installed worker was available in the audited local baseline.

## New coverage

`tests/test_explicit_zoning.py` checks 1/2/3 groups, invalid/empty groups,
equal end uses, legacy behaviour, holes, floor elevations, conserved extensive
areas and floor/ceiling mass. It verifies intentional three-zone cadastral
preparation and a low/high receiver-height shading case. Same-method route tests
cover every group count and Dynamic_RC 5R1C/7R2C, Monthly_SS, simplified sum and
collapse, and VBDD sum and collapse, including shared carrier conversion and
zone allocation. These are full annual sensible input-route checks with mixed
zone end-use schedules, not a claim of measured-building accuracy.

`tests/test_study.py` checks immutable snapshots, zero overrides, original
library preservation, area drivers, unsupported conversions, CSV validation,
strict sequencing, failure isolation, stop behaviour, retry, provenance-verified
resume, tampered output detection, prepare-only status, comparison failures and
real sequential thermal three-zone route parity.

The existing moisture tests retain their earlier topology fixtures. New
three-zone moisture behaviour is not independently qualified merely because
generic loops accept it. Add a declared wet-boundary study and latent reference
checks before using a three-zone moisture result as a scientific benchmark.
Likewise, the small new shading test checks group-height consequences; it does
not replace an independent urban solar/shading validation dataset.

The [shape catalogue](<parametric_footprints.md>) has additional analytical,
courtyard/shading and all-forward-family route checks in
`tests/test_parametric_shapes.py`. Its supplied 36-job Monthly_SS energy plan
checks all six footprints, three zone counts and both input routes, declaring
18 equality pairs. Shape/method/zoning differences are not equality assertions.

## Recommended test tiers

1. **Local development:** run changed-unit/contract tests and the exact existing
   suites owning the changed physics. This catches malformed settings before
   producing large result folders.
2. **Quick end-to-end:** `study_quick.json` runs two sequential jobs, one per input
   format, three zones, Monthly_SS plus shared energy. Declare one parity pair.
3. **Routine modelling comparison:** `study_example.json` executes six jobs:
   1/2/3 zones × GeoJSON/tabular. `engine=all`, `zone_mode=both` invokes the existing
   energy comparison variants. It declares three same-method route pairs.
4. **Footprint coverage:** `study_shapes.json` executes the shape plan above;
   use it after modifying footprint generation or its parameter interface.
5. **Legacy preservation:** `study_legacy.json` executes the supplied five-building
   GeoJSON and tabular datasets as a separate pair. No zone-count override is
   supplied, so its historic interface-mass convention stays unchanged.
6. **Release:** run the complete unit/regression suite, independent preserved
   Monthly_SS_simplified golden-output check, the selected sequential matrices and existing
   source/result audits as appropriate. Native Excel verification is a separate
   check when the verification workbooks or their numerical baselines change.

Modelling plans are demonstrated in the walkthrough. For software checks,
use the main interpreter from installation, from the project root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_explicit_zoning.py tests/test_study.py -q
.\.venv\Scripts\python.exe -m pytest -m "not opendsm and not bestest" -q -p no:cacheprovider --junitxml=outputs/main_tests.xml
.\.venv\Scripts\python.exe scripts/check_test_evidence.py outputs/main_tests.xml
```

The main-runtime tier intentionally deselects the `opendsm` marker and is not
full-backend validation. It also deselects `bestest`: those tests need the DRYCOLD
weather file of ASHRAE Standard 140, which is not stored in the repository, and fail
without it ([BESTEST validation](<bestest_validation.md>)). Tests are selected by
marker, never skipped:

| Purpose | Selection |
|---|---|
| CI job `main`, and any machine without the weather file | `-m "not opendsm and not bestest"` |
| Main suite with the weather file (`DT_BESTEST_WEATHER` set) | `-m "not opendsm and not bestest_full"` |
| Full BESTEST matrix (3 to 7 minutes) | `-m bestest_full` |
| OpenDSM backend (worker selected with `DT_OPENDSM_PYTHON`) | `-m opendsm` |

With the optional worker installed and selected and `DT_BESTEST_WEATHER` set, a run
without `-m` selects all of them:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --junitxml=outputs/full_tests.xml
.\.venv\Scripts\python.exe scripts/check_test_evidence.py outputs/full_tests.xml
.\.venv\Scripts\python.exe -m dt_prototype.Monthly_SS_simplified.model3.test_model3
```

Choose a new evidence filename for a new recorded check. Stop on nonzero exit
codes; `check_test_evidence.py` rejects empty, failing, errored or skipped test
runs. Read the testsuite count in that JUnit file when a release tool requires
`--expected-tests`: console test/subtest counts and JUnit records differ.
Do not reuse a hardcoded count from another source state.


The matrix rows and all selected calculation settings are in one CSV. The study
configuration holds shared defaults once. `run_log.csv` shows each job state;
the manifest records effective settings. `comparisons.json` reports monthly
and annual parity checks using `abs(delta) <= 1e-6 + 1e-9*abs(reference)` in the
native column units, with exact identities/categories and matching missingness.
It rejects missing/duplicate identities or schema drift rather than comparing
only a convenient common subset. A failed parity pair fails the study even if
both simulations completed.

The supplied parametric example deliberately uses services on the ground floor
and residential above. Its one-zone case uses the main residential schedule;
it is not an operation-preserving collapse of the mixed-use cases. Declared
equality pairs are only within a fixed zone count and method. For a zoning-only
sensitivity experiment, assign the same end use to all groups first, or document
an explicit aggregate schedule. Do not attribute a schedule change to zoning.

Use `compare_to` only for equivalent source routes/repeated cases. To study
weather, envelope, systems, setpoints or zone count, retain the values and
differences in the combined results without labelling a scientifically expected
difference as an equality-test failure. `engine=all` already exports its own
model differences and analytical balance diagnostics in each energy result.

`energy/all` runs both RC networks, Monthly_SS, simplified cases and direct,
temperature-linear and fixed-utilisation VBDD cases. It also generates the
existing curve/PV sensitivity and reporting outputs. `thermal/all` uses both RC
networks and one selected variant of each monthly family, without carrier
conversion. For a transparent one-variant experiment, use one engine per row.
There is no new lightweight report/cache mode in this release.

## Evidence and interpretation

Retain JUnit, the master CSV, study JSON, run log, resolved recipes, prepared
inputs, per-stage manifests and comparison results together. Record failures and
skips, rather than replacing old evidence or changing expected outputs to pass.
The implementation report records the actual final commands/counts separately.

Frozen historical reports and verification workbooks keep their provenance.
New explicit zoning preserves aggregate slab-face mass but changes its
distribution among independent zones. That is a declared modelling change from
the legacy split; no promise of equal one/two/three-zone energy is appropriate.
Current tests establish software consistency, limiting-case behaviour and
reproduction boundaries, not measured accuracy or normative compliance.
