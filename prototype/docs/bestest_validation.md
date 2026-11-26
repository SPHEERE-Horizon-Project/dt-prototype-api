# ASHRAE 140-2007 BESTEST comparison of Dynamic_RC (5R1C and 7R2C)

Run on 14 November 2026 with software version 0.6.0. No solver code was changed for
this work. The thirteen cases are expressed through the existing inputs only.
Evidence: [reports/bestest_20261114](../reports/bestest_20261114/README.md).

**Re-run on 15 November 2026 with version 0.7.0** after the 5R1C heat-capacity correction
(WP17b, owner's decision: C_m without surface resistances, ISO 13790 G.7, and with both
faces of internal slabs, ISO 13786 Annex A). The 7R2C results are unchanged; the 5R1C
results below are those of 0.7.0, with the 0.6.0 values where they help. Evidence and the
regenerated record: [reports/wp17b_5r1c_capacity_20261115](../reports/wp17b_5r1c_capacity_20261115/README.md)
(`bestest/result_tables.md`); the 0.6.0 record is kept as
`data/bestest/expected_results_v0.6.0.csv`.

This is a comparative test. It shows where the two networks sit relative to a set of
detailed simulation programs on a specified building. It does not establish accuracy
against a measured building, and it does not apply to the monthly solvers.

## Result

Reference: ANSI/ASHRAE Standard 140-2007 ranges as tabulated in the GARD Analytics
report for EnergyPlus 6.0.0.023 (November 2010). 48 outputs per network: annual and
peak heating and cooling for nine conditioned cases, and maximum, minimum and mean
zone air temperature for four free-float cases. `borderline` means outside the range
by no more than 5 % of the nearer bound, or 0.5 K. Case 195 has one reference
program and is reported as a difference, not classified.

| Input set | Network | Within | Borderline | Outside | Case 195 (difference only) | 0.6.0 (14 Nov) |
|---|---|---|---|---|---|---|
| S1 (recommended) | 7R2C | 40 | 3 | 1 | 4 | unchanged |
| S1 | 5R1C | 38 | 6 | 0 | 4 | 33 / 5 / 6 |
| S0 | 7R2C | 39 | 3 | 2 | 4 | unchanged |
| S0 | 5R1C | 40 | 4 | 0 | 4 | 31 / 4 / 9 |

One step per hour. With four steps per hour the counts are 41/2/1 for S1 7R2C and
40/4/0 for S1 5R1C (35/3/6 in 0.6.0). For context, the reference report shows
EnergyPlus 6.0 outside the range in 8 of 62 load comparisons and 2 of 10 free-float
comparisons.

- **Low-mass cases (600, 620, 640, 650):** every load is within range or borderline
  for both networks and both input sets.
- **High-mass cases (900, 920, 940, 950), 7R2C:** every load is within range with S1.
- **High-mass cases, 5R1C:** since the capacity correction every output is within range
  or borderline in both input sets (S1: 21 within, 1 borderline). In 0.6.0 annual heating
  was above the range in 900 (2.35 against a maximum of 2.04 MWh; now 1.71) and 940,
  cooling above the range in 950, and the free-float swing too wide (900FF minimum −10.8
  against −6.4 °C; now −6.1).
- **Free-float minimum, low mass (600FF):** 7R2C is 1.4 K below the range, 5R1C 0.2 K
  (borderline).
- **Case 195 (solid conduction, low-emittance surfaces):** heating is 17 % to 21 %
  above the single reference with S1. The software cannot represent an exterior
  emittance of 0.1.

## How the cases are represented

Section 5.1.5 of the Standard allows equivalent inputs where a program cannot take a
specified value, provided they have a mathematical, physical or logical basis, are
applied to all cases and are documented. Two input sets were fixed before any case
was run and are both reported.

**S0, minimum equivalence**: only what is needed to run the cases.

| Item | Specification | Input used | Basis |
|---|---|---|---|
| Window area and orientation | 12 m2 on the south wall (or 6 m2 east and 6 m2 west) | Window-to-wall ratio 12 / 75.6 = 0.15873; all 75.6 m2 of external wall assigned to the window orientation(s) | The software has one ratio for all external walls. Glazed area, glazing orientation and total opaque wall area are exact; only the orientation of the opaque wall area differs |
| Air flows at 1609 m | 0.5 ach infiltration; 1703.16 m3/h night ventilation | 0.41 ach; 1400 m3/h (10.80 ach) | Tables 2 and 10 of the Standard, for programs with a fixed sea-level air density |
| Floor | 1 m of insulation over ground at 10 C | Floor declared adiabatic | Section 5.2.1.5 states the floor is effectively decoupled from the ground. The software's ground floor exchanges with outdoor air at 0.7 U, and the 7R2C network needs one internal-mass surface |
| Mechanical system | 100 % convective, 1000 kW | System template with convective fraction 1.0, efficiencies 1.0, capacities 1000 kW | The default ideal load is 65 % convective |
| Free float | No mechanical system | Zero capacity and unreachable set-points | |
| Initial state | Preconditioning | Second pass started from the end-of-year temperature of the first | Largest change between passes: 0.006 MWh, 0.19 K |

**S1, S0 plus equivalences taken from tables of the Standard.**

| Item | Specification | Input used | Values |
|---|---|---|---|
| Glazing angular dependence | Table 7 | Seasonal window coefficients equal to (solar transmitted with Table 7) / (solar transmitted with the software's constant SHGC), from the weather file | South: 0.834 April to September, 0.959 October to March. East and west: 0.947 and 0.917. Hemispherical SHGC from Table 7: 0.705 |
| Opaque wall orientation | Walls on four facades | Wall absorptance that conserves the annual solar energy absorbed by the opaque walls | 0.373 for south-window cases, 0.568 for east/west cases, in place of 0.6 |
| Surface coefficients | 8.29 and 29.3 W/m2K; 3.73 and 25.2 for Case 195 | Insulation thickness adjusted so the air-to-air resistance with the software's fixed 7.7 and 25.0 equals the Standard value | Low-mass wall 66.0 to 65.4 mm (U 0.5104 to 0.5144); Case 195 wall 66.0 to 71.5 mm (U 0.4769) |

Every intermediate number is stored per case in
`reports/bestest_20261114/equivalence_steps/`. The complete list of specification
items, including those that no input can represent, is
[data/bestest/deviation_register.csv](../data/bestest/deviation_register.csv).

S1 is the better representation of the specification. S0 shows what happens without
the table-based equivalences: Case 600 cooling is 7.66 MWh with S0 and 6.41 MWh with
S1 (5R1C), because a constant SHGC overstates summer gains through a south window.

## Results, input set S1, one step per hour

(b) borderline, (O) outside. 5R1C of version 0.7.0, with the 0.6.0 value in brackets
where the classification changed. Full tables for both sets and both time steps:
[0.7.0](../reports/wp17b_5r1c_capacity_20261115/bestest/result_tables.md),
[0.6.0](../reports/bestest_20261114/result_tables.md).

| Case | Output | Reference | 5R1C | 7R2C |
|---|---|---|---|---|
| 600 | heating / cooling [MWh] | 4.296–5.709 / 6.137–8.448 | 4.791 / 6.345 | 5.350 / 6.707 |
| 600 | peak heating / cooling [kW] | 3.437–4.354 / 5.965–7.188 | 3.853 / 5.916 (b) | 4.179 / 6.203 |
| 620 | heating / cooling [MWh] | 4.613–5.944 / 3.417–5.482 | 5.099 / 4.123 | 5.697 / 4.379 |
| 620 | peak heating / cooling [kW] | 3.591–4.379 / 3.634–5.096 | 3.860 / 3.859 | 4.188 / 4.192 |
| 640 | heating / cooling [MWh] | 2.751–3.803 / 5.952–8.097 | 2.974 / 6.068 | 3.333 / 6.405 |
| 640 | peak heating / cooling [kW] | 5.232–6.954 / 5.884–7.126 | 6.035 / 5.867 (b) (5.902) | 6.253 / 6.126 |
| 650 | cooling [MWh] / peak [kW] | 4.816–7.064 / 5.831–7.068 | 4.997 / 5.780 (b) | 5.398 / 6.043 |
| 900 | heating / cooling [MWh] | 1.170–2.041 / 2.132–3.669 | 1.712 (2.351 O) / 2.507 | 2.004 / 2.596 |
| 900 | peak heating / cooling [kW] | 2.850–3.797 / 2.888–3.932 | 3.481 / 3.103 | 3.770 / 3.215 |
| 920 | heating / cooling [MWh] | 3.261–4.300 / 1.840–3.313 | 3.807 / 2.624 | 4.267 / 2.735 |
| 920 | peak heating / cooling [kW] | 3.308–4.061 / 2.385–3.505 | 3.670 / 2.948 | 3.959 / 3.168 |
| 940 | heating / cooling [MWh] | 0.793–1.411 / 2.079–3.546 | 1.172 (1.522 O) / 2.427 | 1.345 / 2.501 |
| 940 | peak heating / cooling [kW] | 3.980–6.428 / 2.888–3.932 | 5.686 / 3.103 | 6.006 / 3.215 |
| 950 | cooling [MWh] / peak [kW] | 0.387–0.921 / 2.033–3.170 | 0.541 (1.013 O) / 2.423 | 0.604 / 2.571 |
| 195 | heating / cooling [MWh] | 4.167 / 0.414 | 4.883 (+17 %) / 0.347 (-16 %) | 5.030 (+21 %) / 0.464 (+12 %) |
| 600FF | max / min / mean [C] | 64.9–75.1 / -18.8 to -15.6 / 24.2–27.4 | 65.2 / -19.0 (b) / 25.1 | 66.5 / -20.2 (O) / 24.8 |
| 650FF | max / min / mean [C] | 63.2–73.5 / -23.0 to -21.0 / 18.0–20.8 | 63.5 / -23.1 (b) / 18.5 | 65.0 / -23.2 (b) / 18.9 |
| 900FF | max / min / mean [C] | 41.8–46.4 / -6.4 to -1.6 / 24.5–27.5 | 42.7 (46.6 b) / -6.1 (-10.8 O) / 25.2 | 42.7 / -6.6 (b) / 24.8 |
| 950FF | max / min / mean [C] | 35.5–38.5 / -20.2 to -17.8 / 14.0–15.3 | 36.2 (39.8 O) / -20.5 (b) (-21.5 O) / 14.0 | 36.3 / -20.4 (b) / 14.2 |

Heating is zero in cases 650 and 950, as specified. Peak heating falls on 4 January
and peak cooling on 16 or 17 October (south windows), 26 July (east/west windows)
or 2 September (Case 950).

## Diagnosis

**5R1C in the high-mass cases (0.6.0, corrected in 0.7.0).** In 0.6.0 the single capacity
of the 5R1C network for Case 900 was 7.7 MJ/K (160 kJ/K per m2 of floor), from the ISO 13786
internal areal capacity of each construction at a 24 h period with the surface resistances
included. The 7R2C network carries 14.5 MJ/K in its two capacities, close to the 14.7 MJ/K
of concrete inside the insulation. With about half the storage, the 5R1C building behaved
like a medium-mass building: it stored less solar heat (heating high in 900 and 940),
followed the outdoor swing more closely (900FF and 950FF extremes) and gained less from
night ventilation (950 cooling). Since 0.7.0 the capacity omits the surface resistances
(below): Case 900 carries 12.5 MJ/K (261 kJ/K per m2) and every high-mass output is within
range or borderline. In the low-mass cases the capacity moves from 1.88 to 1.97 MJ/K (7R2C
1.9 MJ/K); one output, 640 peak cooling, moves from within to 0.3 % below its range at one
step per hour (5.867 against 5.884 kW) and is within at four steps per hour.

**5R1C capacity: check against ISO 13786/13790 and simulated options (15 November 2026,
WP17a), and the correction (WP17b).** The ISO 13786 calculation is correct (Annex D examples
reproduced), but the 0.6.0 capacity included the surface resistances, which ISO 13790 clause
G.7 leaves out and which the 5R1C network already models as H_ms; internal slabs also counted
their ceiling face twice. Without the surface resistances case 900 carries 12.5 MJ/K (Annex A
method 13.3 MJ/K) instead of 7.7. The owner chose the option without surface resistances,
with both faces of internal slabs; it is the default since 0.7.0 (BESTEST has no internal
slabs, so the slab fix does not affect it). Options simulated in WP17a, input set S1, 5R1C,
high-mass / low-mass outputs within–borderline–outside:

| Option | 1 step per hour | 4 steps per hour |
|---|---|---|
| 0.6.0 (ISO 13786, 24 h, surface resistances included) | 15-1-6 / 18-4-0 | 15-1-6 / 20-2-0 |
| Without surface resistances (ISO 13790 G.7): **default since 0.7.0** | **21-1-0** / 17-5-0 | **20-2-0** / 20-2-0 |
| ISO 13786 Annex A effective thickness (ISO 13790 Table 11), no surface resistance | **21-1-0** / 17-5-0 | **20-2-0** / 20-2-0 |
| Annex A with the A.3 surface-resistance correction | 19-1-2 / 18-4-0 | 19-1-2 / 20-2-0 |
| ISO 13790 Table 12 classes, very light to very heavy (same class for all cases) | at best 20-2-0 (heavy) / 5–9 within, 11–16 outside | – |
| Present capacity × 0.5, 1.5, 2, 3 | at best 20-1-1 (× 1.5) / 7–17 within, 4–14 outside | – |

Only the options that change the capacity per construction improve the high-mass cases
without pushing the low-mass cases out of range (one low-mass output, 640 peak cooling, moves
0.3 % below its range at one step per hour). Reports: `reports/wp17a_5r1c_capacity_20261115/`
(options) and `reports/wp17b_5r1c_capacity_20261115/` (the correction; the re-run matrix
reproduces the WP17a option exactly).

**Free-float minima.** All minima occur in the night of 4 January, the coldest of the
year. The two networks are 0.1 K to 1.4 K below the range in the low-mass cases. The
long-wave exchange with the sky is fixed in both networks (deviation D10), and the
floor mass is the only internal storage.

**Case 195.** With the Standard's low-emittance surface coefficients (S1) heating
falls from +24 % to +17 % (5R1C). The remainder is consistent with the exterior
long-wave loss, which both networks compute for an emittance near 0.9. The reference
is one program; EnergyPlus differs from it by +2 % on heating and +10 % on cooling.

**Time step.** Going from one to four steps per hour changes annual loads by up to
4.8 % and free-float temperatures by up to 1.1 K. Eight classifications improve and one
gets worse (950FF mean temperature, S1 5R1C, to borderline). (0.6.0: 4.7 %, 1.3 K, five
better and two worse.)

**Sensitivities (one step per hour, 0.7.0).**

| Variant | Cases | Effect |
|---|---|---|
| Floor to outdoor air instead of adiabatic (5R1C) | 600, 900, 600FF, 900FF | Heating +1.7 % to +4.3 %, cooling -0.8 % to -2.2 %, temperatures -0.1 to -0.4 K |
| Default ideal load, 65 % convective | 600, 640, 900, 940 | Annual heating +7 % to +17 %, annual cooling +7 % to +13 %, peaks +5 % to +29 % |

## What this shows about the software

These are observations for the roadmap. Items 1 and 2 have since been acted on (WP16,
WP17b); the others are unchanged.

1. **The default ideal load is not purely convective.** Thermal-only runs
   (`plants=false`) deliver 35 % of the load radiatively. Against a convective ideal
   system this raises annual loads by 7 % to 17 % on this building. A convective
   ideal load needs a system template and `plants=true`. Since 15 November 2026 (WP16)
   `dynamic.ideal_load_convective_fraction = 1.0` with `plants=false` gives the same
   result: it reproduces the recorded values of cases 600 and 900 (S1, both networks)
   within 1e-6 (`tests/test_ideal_load_fraction.py`). The record stays on the template
   route and the default stays 0.65.
2. **5R1C under-represented heavy constructions (0.6.0).** See the diagnosis above.
   Corrected in 0.7.0 (WP17b): the capacity omits the surface resistances and counts both
   faces of internal slabs, and every 5R1C high-mass output is within range or borderline.
   The 7R2C network, with two capacities, remains the more detailed choice when thermal
   mass matters.
3. **One window-to-wall ratio serves all external walls.** Orientation-specific
   glazing needs the facade assignment used here, which moves opaque wall area.
4. **Ground floors exchange with outdoor air at 0.7 U.** A specified ground
   temperature cannot be entered.
5. **7R2C needs at least one internal-mass surface.** A room with only external
   surfaces cannot be run without declaring one of them adiabatic.
6. **Glazing has a constant SHGC for direct radiation.** The seasonal window
   coefficients can carry an angular correction, as done in S1.
7. **Weather-file radiation timing is not checked.** In the supplied DRYCOLD EPW the
   diffuse column is consistent with a sun position 30 minutes earlier than the
   reader assumes; the global column is correctly timed.

## Limits

- The facade assignment, the equivalent absorptance and the seasonal glazing
  coefficients conserve annual or seasonal totals, not hourly profiles. Peaks and
  free-float extremes are therefore less certain than annual loads.
- Interior solar distribution and sky long-wave exchange are fixed by each network.
- The reference ranges are the spread of other programs, including some known to
  be imprecise. A value within a range is consistent with them, not proven correct.
- The weather file is the Standard's and is not stored in this repository. Its
  statistics match Table A1-1 of the Standard (mean dry-bulb 9.71 C, global
  horizontal 1831.9 against 1831.82 kWh/m2, direct normal 2353.7 against 2353.58).

## Reproducing

The weather file is the Standard's and is not stored in this repository. Give its path
in `DT_BESTEST_WEATHER`, the normal way; the tests otherwise look beside the repository
(`..\ASHRAE_140_BESTEST\Weather data file\DRYCOLDTMY.epw`).

```powershell
$env:DT_BESTEST_WEATHER = (Resolve-Path "<folder>\DRYCOLDTMY.epw").Path
$weather = $env:DT_BESTEST_WEATHER
python scripts/bestest/run_cases.py --weather $weather --output outputs/my_bestest/base_1 --steps-per-hour 1
python scripts/bestest/run_cases.py --weather $weather --output outputs/my_bestest/base_4 --steps-per-hour 4
python scripts/bestest/report.py --runs outputs/my_bestest --evidence outputs/my_bestest/evidence
```

Each run takes about two seconds per case and network at one step per hour. To
inspect the generated inputs of one case, use `scripts/bestest/build_cases.py`.

Tests are in `tests/BESTEST/`; the weather fixture is in `tests/conftest.py`. Tests are
selected by marker, never skipped. The specification and record checks need no
weather file and always run. Every test that reads the weather file carries the marker
`bestest` and fails when the file is not found, so a machine without it (such as the
GitHub CI job) selects `-m "not opendsm and not bestest"`. With the file, the main suite
is `-m "not opendsm and not bestest_full"`, which includes one annual case, and the whole
matrix (3 to 7 minutes) is selected on its own:

```powershell
python -m pytest -m bestest_full
```
