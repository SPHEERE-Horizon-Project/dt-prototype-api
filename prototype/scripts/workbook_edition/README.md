# Building a new verified workbook edition

The six monthly workbooks are fixed-layout formula companions. Their formulas
never change between software versions; their **prepared inputs** (monthly
moments, capacities, solar gains, mapped cases) and **frozen references**
(Python results used by the check sheets) must be regenerated whenever the
physics changes. These tools do that reproducibly and verify the result.

| Tool | Role |
|---|---|
| `workbook_values.py` | Generate every prepared-input and reference value from the Python source on `PYTHONPATH` and a completed all-engine energy run |
| `workbook_compare.py` | Compare generated values with a workbook by header and identity keys (never by position); emit a write plan of changed constant cells; refuse formula targets |
| `write_workbook_values.ps1` | Write planned cells through native Excel, recalculate fully, scan errors, save (Windows + Excel) |
| `build_edition.py` | Copy a source edition, plan, write values plus provenance metadata, re-compare |
| `preservation_audit.py` | Prove that all formulas, styles, validation, names and chart parts are unchanged and only planned cells changed |

Native verification after building uses
`reports/review_20261112/workbook_tools/` (`excel_recalc.ps1`,
`verify_excel_copies.py`, `excel_perturb.ps1`).

## Procedure (as used for v0.6.0)

1. Run `runners/run_Energy_carriers.py --engine all --zone-mode both` for
   `configs/example.json` and `configs/example_shading_detailed.json` with the
   **old** source (from its backup) and with the **new** source.
2. **Prove the mapping:** run `workbook_values.py` with the old source and
   compare it with the existing edition (`workbook_compare.py`). It must
   reproduce every cell (v0.6.0: 132,470 cells, 0 mismatches). Do not continue
   otherwise.
3. Generate values with the new source and run `build_edition.py` into a new,
   versioned folder (never overwrite a verified edition).
4. Verify natively: full recalculation of every VBDD variant, live
   `Energy_Monthly`/`Energy_Annual` against the new Python run, all check
   sheets PASS, VBDD reference regenerated from workbook inputs, a read-only
   perturbation, and `preservation_audit.py` against the source edition.
5. Record hashes and evidence in `spreadsheets/WORKBOOK_MANIFEST.json` and a
   dated `reports/workbooks/verification_*.json`; update the documentation.

`Shading` sheets are not regenerated: they hold preprocessed irradiation and
must be rebuilt only if geometry, weather or shading code changes (check the
`shading_monthly.csv` exports of both runs first).
