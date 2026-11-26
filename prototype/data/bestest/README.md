# ASHRAE 140-2007 BESTEST data

Inputs for the comparison described in [docs/bestest_validation.md](../../docs/bestest_validation.md).

| File | Content | Source |
|---|---|---|
| `specification.json` | Geometry, constructions, window, air flows, gains, controls, site | ANSI/ASHRAE Standard 140-2007, Section 5.2 and Annex A1; table and section numbers are given per item |
| `cases.csv` | The thirteen cases as differences from Case 600 | Sections 5.2.1 to 5.2.3.5 |
| `reference_ranges.csv` | Minimum and maximum of the reference programs per case and output | Standard 140-2007 ranges as tabulated in GARD Analytics, *EnergyPlus Testing with Building Thermal Envelope and Fabric Load Tests from ANSI/ASHRAE Standard 140-2007*, EnergyPlus 6.0.0.023, November 2010, Appendix B (includes DOE-2.1E and BLAST 3.0-334) |
| `deviation_register.csv` | Every specification item the software cannot take directly, how each input set handles it, and the effect expected before the runs | Written before the first run |
| `expected_results.csv` | Values and classifications produced on 15 November 2026 with version 0.7.0, after the 5R1C heat-capacity correction (WP17b); 7R2C rows identical to the 0.6.0 record | `scripts/bestest/run_cases.py`, written by `reports/wp17b_5r1c_capacity_20261115/record_bestest.py` |
| `expected_results_v0.6.0.csv` | The record of 14 November 2026 (version 0.6.0), kept unchanged | `scripts/bestest/run_cases.py` |

Layers in `specification.json` are listed inside to outside, as in the Standard. The
builder writes them outside to inside, which is the convention of the envelope library.

The underfloor insulation has density 0.01 kg/m3 and specific heat 1 J/(kg K): the
Standard asks for the minimum the program allows.

Case 195 is Case 600 without windows, infiltration and internal gains, with a 20/20
thermostat, exterior solar absorptance 0.1 and infrared emittance 0.1 on both faces
(Sections 5.2.3.1 to 5.2.3.5). Its roof and floor are those of Case 600.

The weather file `DRYCOLD.TMY` (EPW conversion) is distributed with the Standard and
is not stored here.

`expected_results.csv` is a record for regression. A status of `outside` in it is a
documented finding, not a target to preserve: if a later change moves a value, the
record is regenerated and the change explained in a dated report.
