# Reusable workflow implementation — 12 November 2026

The first implementation stage is complete using the supplied examples.
Existing numerical methods and default outputs are preserved. The additions
make solver selection more consistent, allow optional reporting work to be
omitted, and provide small reusable sampling and KPI tools.
See the [usage guide](reusable_tools.md), [architecture](architecture.md),
[workflow diagrams](workflows.md) and [case-study rationale](case_studies_and_tests.md).

## Backup before implementation

Before editing implementation files, the complete working software was archived
to the workspace's sibling `backups/DT_Prototype_20261112_before_implementation.zip`.
It contains 6,789 files (299,219,376 compressed bytes), including original
inputs, code, tests, documentation, workbooks, reports and existing outputs.
Only `__pycache__` and `.pytest_cache` directories were excluded. Every archived
file was checked against its source with SHA-256. The matching
`.manifest.json` sidecar records every file hash.

Archive SHA-256:

```text
1f7230c6fb23e5323c55bf8b3db9dbfeca11dbccb2dada406277c4a743839f03
```

To restore or inspect it, extract into a new empty directory and retain the
archive and sidecar. The source-only `implementation_baseline` sibling was
extracted from this archive for the before/after run. This is the state after
the earlier architecture review, immediately before the present implementation.

## Changes and rationale

| Change | Purpose and boundary |
|---|---|
| Static `common/solvers.py` catalogue | Centralise forward family/network names, capabilities and comparison ordering used by CLI, study, pipeline and schema generation. Physical adapters retain their existing interfaces. |
| Optional `diagnostics=core` | Omit extra sensitivity calculations, figures and zone report pages while retaining selected physical calculations, primary exports and balance checks. `full` remains the default. |
| `scripts/sample_study.py` | Generate explicit seeded, paired scenario rows for the existing sequential runner. Support uniform, integer and numeric-choice distributions and bounded rejection constraints. |
| `scripts/postprocess_energy.py` | Read completed shared-energy exports and explicit criteria to calculate annual grid import, area-weighted intensity and paired savings. Keep criteria and input/code/output hashes with results. |
| `portfolio_coincident_peaks` | Calculate peaks of aligned summed native Dynamic_RC loads, with clock, missingness and sign checks. Existing sums of individual peaks remain unchanged. |
| Examples, tests and documentation | Supply executable definitions, explain contracts and assumptions, and update Mermaid workflows and test ownership. |

No new runtime dependencies, plugin framework, persistence service or parallel
executor were introduced. The original example datasets, physical equations,
inverse fitting algorithms, independent assessment calculators and workbook
files were retained. The added floor-area CSV explicitly derives areas from
the supplied tabular zone data.

## Observed verification

| Check | Result |
|---|---|
| Complete suite, including isolated OpenDSM | **777 tests plus 3 subtests passed** in 468.28 seconds; **780 JUnit records**, zero failures, errors or skips |
| New reusable-tool checks | 26 collected tests, including analytic KPI/peak expectations, invalid/missing data, reproducibility, constraints, preflight and full/core equivalence |
| Fresh five-building default run versus archived source | **320 CSV tables**, including compressed interval tables: **maximum absolute numerical difference 0.0**, exact categories/missingness and matching inventory |
| Five-building, all-engine core versus full | **317 retained CSV tables**: **maximum absolute numerical difference 0.0**; three sensitivity CSVs intentionally omitted |
| Executed sampled example | Three shared parameter draws, two scenarios each: **six complete jobs**, three pairs and **36 KPI rows** |
| Verified sampled-study resume | Same attempt directories and unchanged result-table hashes |
| Supplied five-building KPI criteria | **12 KPI rows**, complete building and portfolio coverage |
| Independent simplified model smoke check | Passed forward bounds, carrier balance, renewable caps and signature-calibration structure |
| Independent LCC/LCA/Circularity checks | Source benchmarks and saved workbook checks passed; no native Excel recalculation performed |

Default reproduction permits disclosed code-hash changes only; numerical,
identity, missing-value, inventory and physical-manifest checks remain enforced.
The core comparison separately asserts the exact omitted inventory and retained
physical validation. It is not presented as an identical full diagnostic report.
No general runtime speed-up factor is claimed from these checks.

The new tests exercise staggered building peaks, unequal areas, negative savings,
zero baselines, ambiguous representations, incomplete years and source-boundary
differences. Their expected results are analytical or contract invariants,
rather than new snapshots generated from the same implementation.

## Evidence and reproduction

Compact retained evidence:

- [Validation and backup/source audit](../reports/implementation_20261112/validation.json)
- [Default numerical comparison](../reports/implementation_20261112/reproduction.json)
- [Core numerical comparison](../reports/implementation_20261112/core_comparison.json)
- [Sampled-study and KPI verification](../reports/implementation_20261112/workflow_verification.json)
- [Full-suite JUnit](../reports/implementation_20261112/tests.xml)
- [Main environment](../reports/implementation_20261112/main_environment.json) and
  [OpenDSM worker environment](../reports/implementation_20261112/worker_environment.json)
- [Independent assessment evidence](../reports/implementation_20261112/assessments.json)

Detailed local commands, logs, generated criteria, baseline/current/core energy
runs and the six-job study are under `outputs/implementation/`. The backup and
baseline extraction remain outside the software folder. Generated output
directories are evidence, not additional source dependencies.

Validation used Windows x64, Python 3.12.14 and the recorded main dependencies.
The optional worker used OpenDSM 1.2.7 through a new local Python environment
pointing to existing isolated worker packages. This repaired the missing old
launcher without reinstalling or changing those packages. Its local package
path is not a portable installation recipe; use [installation](installation.md)
to build an independent worker.

The successful full suite used a fresh short `--basetemp=../t_20261112` directory
to avoid Windows path-length failures when OpenDSM saves models. Earlier
diagnostic attempts without a configured worker or with a long temporary path
are retained in local logs; they are superseded by the complete passing run.
For a rerun choose another new disposable short directory: pytest may delete
an existing `--basetemp` directory. Follow [development](development.md) and
[sequential validation](sequential_validation.md) for test commands.

## Scope of the next stage

The sampled bounds are illustrative. The tools do not infer uncertainty
distributions, estimate arbitrary covariance, qualify M&V savings, or optimise
physical building parameters. Physical calibration and measured holdout
validation still need explicit data, targets and acceptance criteria.

Add project-specific KPIs as small pure functions over explicit exports, with
criteria defining units, denominator, temporal support and aggregation. Preserve
the source-selection/provenance checks and add analytical tests for each new
quantity. For new inverse solvers, use the existing inverse backend contract;
for new forward solvers, add a physical adapter and capability entry. Keep these
changes separate from site-specific geometry/data cleaning scripts.
