# Physics corrections — 12 November 2026 (version 0.6.0)

This record implements the deviations found by the
[engineering review](review_20261112.md). Version 0.5.1 → **0.6.0**, because
thermal results change. Methods for the wall parameters are in
[ISO 13786 and VDI 6007-1 dynamic parameters](wall_dynamic_parameters.md).

## Backup

Before editing, the complete source tree (439 files: source, tests, docs,
configurations, data, workbooks, reports; excluding `outputs/` and caches)
was archived to the workspace sibling
`backups/DT_Prototype_before_physics_corrections_20261112.zip`
(SHA-256 `1bdc150406cc2c03167a0a576af00b9827b04989c9ff5cb0cf17c8bcd874858d`),
with a per-file SHA-256 manifest verified after writing. The "before" runs
below were executed from an extraction of that archive.

## Changes

| Finding | Correction | Files |
|---|---|---|
| ISO 13786 films on the wrong faces (two duplicated routines) | One shared chain-matrix implementation; R_si on the room face, R_se on the far face | `common/wall_dynamics.py` (new); `Dynamic_RC/.../wall_params.py` and `Monthly_SS/.../wall_params.py` now re-export it |
| VDI 6007 R1/C1 evaluated at the outdoor face of multilayer components | Same shared chain, room layer first (identical algebra to TEASER); 2/7-day period rule unchanged | `common/wall_dynamics.py`, comments in `model_7r2c.py` |
| Opaque solar and sky terms used the surface-to-surface U | Air-to-air U_c (ISO 13790 11.3.4) | `Dynamic_RC/.../model_5r1c.py`, `Monthly_SS/.../model_5r1c.py` |
| 5R1C operative temperature (θ_air + θ_s)/2 | θ_op = 0.3 θ_air + 0.7 θ_s (ISO 13790 C.11); reported θ_mr = 2θ_op − θ_air | `Dynamic_RC/.../model_5r1c.py` |
| Battery efficiencies applied to energy bypassing storage; SOC lagged one step | Losses only on stored/drawn energy, same-step SOC, exact PV-side, load-side and storage balances; new `losses` output | `Dynamic_RC/.../pv_system.py` |
| Native collector curve lacked 1/G and could exceed η0 | EN ISO 9806 quasi-steady form shared with the energy layer (η0 0.8, a1 3.5, a2 0.015, mean fluid 51 °C) | `common/solar_collector.py` (new), `Dynamic_RC/.../solar_thermal.py`, `Energy_carriers/preprocessing.py` (refactor, bit-identical) |

Unchanged on purpose: the VDI 2-/7-day period rule, the 5-day parallel
combination, the 7R2C network, the 5R1C `IntFloor` far-face choice (equal
films; orientation to be confirmed separately), the stored layer order and
all input data.

## Verification

| Check | Result |
|---|---|
| New tests `tests/Dynamic_RC/test_wall_dynamics_and_corrections.py` | 35 passed: independent ISO 13786 and TEASER/VDI 4×4 oracles for 7 constructions, inverse relation, thin-layer and massless limits, regression values, steady opaque split, operative weights, battery balances, collector bounds |
| [Independent checks](../reports/review_20261112/independent_checks.json) | 19 PASS, 0 DEVIATION, 1 INFO (pre-correction run kept as `independent_checks_before_correction.json`: 11/7/6) |
| [TEASER convention check](../reports/review_20261112/vdi_teaser_convention_check.json) | All walls equal TEASER's room-face values at the period chosen by the retained rule; ISO κ equals the independent ISO 13786 implementation |
| Unaffected shared inputs (PV, available solar heat, DHW, appliances, fans, auxiliaries) | Identical before/after, maximum difference 0.0 |
| Snapshot tests | `test_five_case_regression.py` and two `test_engine_adapters.py` totals updated to the corrected values; previous values kept in comments |

Complete suite after the corrections: **812 tests plus 3 subtests passed**
(807 main + 5 real OpenDSM), zero failures, errors or skips, in the exact
locked environments ([main JUnit](../reports/review_20261112/tests-v060-main.xml),
[OpenDSM JUnit](../reports/review_20261112/tests-v060-opendsm.xml)); see also
[validation status](validation_status.md).

## Effect on the five example buildings

All-engine energy runs (`--engine all --zone-mode both --diagnostics core`),
annual change after − before, range over buildings/representations:

| Family | Zone heating | Zone cooling | Grid import | Peaks (dynamic) |
|---|---|---|---|---|
| Dynamic_RC 5R1C | +0.1 … +1.9 % | −5.1 … +2.5 % | −0.3 … +0.4 % | heating +0.0 … +1.4 %, cooling −0.2 … +4.1 % |
| Dynamic_RC 7R2C | +0.0 … +0.2 % | +0.6 … +2.2 % | +0.1 … +0.2 % | heating −2.0 … −1.1 %, cooling +0.8 … +2.3 % |
| Monthly_SS (and VBDD monthly/direct zone sum, identical) | +0.2 … +3.9 % | −2.1 … +3.0 % | −0.3 … +0.7 % | — |
| Monthly_SS_VBDD collapsed / linear | +0.2 … +3.9 % | −2.1 … +3.0 % | −0.3 … +0.7 % | — |
| Monthly_SS_VBDD fixed utilisation | +0.0 … +0.4 % | −60 … −2.8 % | −0.8 … −0.1 % | — |
| Monthly_SS_simplified | +0.1 … +3.6 % | −8.3 … +4.0 % | −1.0 … +0.9 % | — |

Ranges cover both the unshaded and the detailed-shading edition. Larger C_m
corrections raise demand; lower opaque solar gains lower cooling, so cooling
changes partly offset. The large fixed-utilisation percentages occur where
cooling is small relative to heating (for example 3.0 → 1.2 MWh against
731 MWh heating) and that variant has no gain utilisation damping.
Machine-readable per-building values:
[unshaded](../reports/review_20261112/before_after_unshaded.json),
[shaded](../reports/review_20261112/before_after_shaded.json),
produced by [compare_before_after.py](../reports/review_20261112/compare_before_after.py).

The supplied example walls are nearly symmetric. Externally insulated
(retrofit) walls change much more in 7R2C: the room-side C1 of the library's
"After 2010" wall rises from 62 to 270 kJ/(m²K).

## Consequences for references and workbooks

- A new **v0.6.0 workbook edition** was built the same day in
  `spreadsheets/v0.6.0/` (unshaded and shaded) with
  `scripts/workbook_edition`: prepared inputs and frozen references
  regenerated, formulas unchanged, verified in native Excel against fresh
  v0.6.0 Python ([record](../reports/workbooks/verification_v060_20261112.json)).
  The v0.5.1 edition remains as the historical verified baseline.
- `reports/shared_energy/` stays a frozen historical fixture (its source
  identity is preserved, as before).
- Earlier dated reports keep their original source states.
