# Simplified monthly naming and workbook verification — 11 November 2026

## Public model name

**Monthly_SS_simplified** is the simplified monthly semi-stationary model.
It is the model historically called **Model 3**; these are not separate solver
families. User instructions, new reports and warning descriptions use the
canonical public name. Preferred Python aliases are `SimplifiedMonthlyEngine`
and `SimplifiedMonthlyRequest`. Existing `Model3Engine`/`Model3Request` imports,
internal `model3` paths, saved output filenames and warning codes remain compatible.

The preserved kernel and its golden CSVs were not changed. Historical reports,
source hashes and upstream provenance retain their original names. The legacy
name in a licence/provenance record does not denote an additional current model.

## What was checked during cleanup

The earlier cleanup verified file preservation, ran the software regressions
and checked standalone LCC/LCA workbook caches. It retained the October and
5 November native Excel verification records. It did not perform a new native
recalculation of the three monthly workbook families at that stage.

## New checks performed on 11 November

All six monthly workbooks (three unshaded baselines and three shaded editions)
were opened read-only in native Excel 16 and fully recalculated. No external
links were refreshed, no inputs changed and no workbook saved. All file SHA-256
hashes remained identical. Formula errors and non-PASS Energy_Check rows: zero.
The maximum active residual was 1.1642e-10 across the retained check quantities.

The current Python source was also executed on the original five buildings in
unshaded and detailed-shading configurations, with all solver families and
both simplified representations. Every stored monthly energy reference value
was compared with those new results using 1e-6 + 1e-9 × |Python| tolerance.

| Edition | Family | Reference comparisons | Mismatches | Maximum absolute difference |
|---|---|---:|---:|---:|
| unshaded | Monthly_SS | 5,100 | 0 | 1.16415e-10 |
| unshaded | Monthly_SS_simplified | 9,180 | 0 | 1.16415e-10 |
| unshaded | Monthly_SS_VBDD | 27,540 | 0 | 1.16415e-10 |
| shaded | Monthly_SS | 5,100 | 0 | 1.16415e-10 |
| shaded | Monthly_SS_simplified | 9,180 | 0 | 1.16415e-10 |
| shaded | Monthly_SS_VBDD | 27,540 | 0 | 2.32831e-10 |

**Total: 83,640 comparisons, zero mismatches and no missing cases/fields.**
The maxima combine fields with different units and are numerical diagnostics,
not physical totals. The full audit records differences separately by field.
Stored VBDD monthly/direct, monthly/linear and fixed/direct reference scenarios
were compared with current Python. Fresh Excel recalculation used each file's
saved settings; variant switching and perturbation tests were not repeated.
The separately retained October/5 November records cover those earlier tests.

## Freshness limits and findings

The workbooks reproduce their original prepared monthly reference cases using
the current software. That does not make them general spreadsheet interfaces
for every new feature. Their layouts still describe the original five buildings
and native/independent-zone-sum/collapsed cases. They do not import raw geometry
or EPW data, trace geometric shadows, reproduce dynamic time integration or
implement moisture modelling. The newer six-shape and explicit three-zone study
matrices have not been independently qualified as new workbook layouts.
New geometry, weather, zoning or shading scenarios need freshly prepared inputs,
an appropriate layout and separate verification references.

Both simplified editions still show the older kernel hash in `README!B7`:
`d0d4add1770f3e21cb9ae178f4ce8d206554a2ec9da1b63c8e50b55373e26f9c`.
The current preserved kernel hash is:
`05a4054a15f6a7971676c256e7aac5519beb68695a49559467f56dbce7a38927`.
Their `README!A7`, `B19` and `B37` also retain historical Model 3 wording.
These are stale provenance/terminology fields despite the passing numerical
comparison. A future revised workbook edition should update that metadata and
record its own validation. Frozen verified workbook files were left unchanged.

**Resolved 12 November 2026.** The kernel hash, the three wording cells and the
`Energy_Guide!B20` evidence pointer were updated through native Excel after a
fresh re-verification; formulas and references are unchanged. See the
[engineering review](review_20261112.md) and its
[verification record](../reports/workbooks/verification_20261112.json).

Detailed JSON, native Excel results and source-hashed fresh runs are retained
under `outputs/naming_workbooks_20261111/` in the parent workspace. The full
prototype also retains the machine-readable summary under
`reports/naming_workbooks_20261111/`. Generated runs remain outside the compact GitHub source package. The six
workbook binaries and compact verification records are included as model documentation.

## Software verification after naming harmonisation

721 tests plus 3 subtests passed (724 JUnit records), with zero failures, errors
or skips, including the real isolated OpenDSM backend. The new compatibility
alias/report-label regression passes. Kernel equations and golden CSVs remain unchanged.
