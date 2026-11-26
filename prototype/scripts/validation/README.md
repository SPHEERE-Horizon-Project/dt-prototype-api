# Validation fixtures generated outside the main environment

## PMV/PPD reference (`tests/fixtures/pmv_reference.csv`)

The ISO 7730 kernel `src/dt_prototype/postprocessing/comfort_pmv.py` is native
(numpy only). It is checked against `pythermalcomfort`, the CBE library, which is
never installed in the main environment: it needs `scipy` and `numba`, which the
locked main environment does not contain.

Generate the fixture in a throw-away environment outside the repository (Git Bash,
from the repository root):

```bash
py -3.12 -m venv ../venvs/pmv_oracle
../venvs/pmv_oracle/Scripts/python.exe -m pip install "pythermalcomfort==4.8.1" pandas
../venvs/pmv_oracle/Scripts/python.exe scripts/validation/make_pmv_reference.py --output tests/fixtures/pmv_reference.csv
```

The first line of the fixture records the library version and the call
(`pmv_ppd_iso(model="7730-2005", round_output=False, limit_inputs=True)`). The
fixture of 15 November 2026 was generated with pythermalcomfort 4.8.1 (numpy 2.5.4,
scipy 1.18.1, numba 0.68.1) and holds:

| Rows | Source |
|---|---|
| 3 | Input sets of the library's `pmv_ppd_iso` docstring, with their published values |
| 1 | The ISO case of the library test `test_no_rounding` (published −0.13201636) |
| 7 | Inputs outside the ISO 7730 clause 4 ranges, from the library tests (library returns NaN) |
| 2000 | Seeded random inputs inside the ranges with a defined PMV |

`tests/test_comfort.py` reads the fixture and requires the kernel to agree within
0.01 PMV and 0.5 PPD points, and to flag the limit cases as not valid. On 15 November
2026 the largest differences on 5000 random cases were 0.003 PMV and 0.15 PPD.

The library's own full validation table (`ts_pmv_ppd.json` in the repository
`FedericoTartarini/validation-data-comfort-models`, which its test suite downloads)
is not included: fetching it is a download that was not made without the owner's
agreement. It can be added to the generator as a further source.
