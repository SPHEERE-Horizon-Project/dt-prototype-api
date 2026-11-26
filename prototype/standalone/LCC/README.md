# Standalone LCC module

This folder contains an independent Python translation and a formula workbook for the investment and operation cost block in `energy_model/outputs/revised_energy_model.xlsx`, worksheet `ENERGY MODEL-DSS`, rows 506–564. It consumes renovation assumptions, technology cost/size/lifetime/replacement/maintenance data, and annual imported/exported electricity plus baseline bills. It does not call the DT-Prototype thermal solvers.

## Run

From this folder, run `python run_lcc.py --input benchmark_case.json --output results` (or run the script with `--help`). The CLI writes JSON results, per-technology CSV detail and a source/input hash manifest. Use a fresh output directory. The benchmark is Design option 1; Lyon, extracted from the source workbook's saved values.

`LCC_calculation.xlsx` is a verification workbook: edit the amber cells on `Inputs`, follow the formula build on `Calculation`, and inspect the frozen source-output comparisons at the bottom. Blue text marks editable assumptions, green text linked/input references, and black text formulas.

## Calculation scope and inputs

The model annualizes electricity import/export prices and maintenance costs using the source's real discount rate and escalation annuity factors. It calculates initial investment, replacement present value, residual value, demolition cost, maintenance, global cost and per-floor-area outputs. It uses the selected block's annual net electricity quantities and baseline electricity/fuel bills as inputs; fuel inflation is present in the source input row 512 but is not referenced by formulas in this block. The energy-carrier and thermal demand calculations remain outside this module.

Technology cost, size and their units must be compatible. The benchmark uses €/m² × m² for envelope measures and €/unit × units or €/kW × kW for equipment. The explicit sizing fields are `base_size`, `sizing_factor`, `size` and `sizing_basis`, with `size = base_size × sizing_factor`. Use a factor of `1.0` when no allowance or oversizing applies. The result detail exports all four fields for review. Legacy inputs containing only `size` remain valid and imply a factor of `1.0`. Project and component lifetimes must be positive. See "Replacements when product inflation equals the discount rate" below for the equal-rate case of source row 533.

The JSON contract has four input groups: `assumptions` (project life, rates, prices and demolition fraction), `renovation` (other installation cost, renovation area and net floor area), `annual_energy` (annual import/export kWh and baseline electricity/fuel bills), and `technologies` (stable asset/category identity, unit cost, explicit sizing, service life, replacement fraction and annual maintenance rate). Each technology's `cost_unit` and `size_unit` must describe compatible quantities. The clarified assets are Heat pump system (three heat pumps), DHW heat pump, Water tank, BACS (Building Automation and Control Systems) and PV system (total installed kW). The envelope assets are named after the whole component: Façade, Roof and Basement (asset IDs `facade`, `roof`, `basement`; the source labels are “Façade insulation”, “Roof insulation” and “Basement insulation”). Use `benchmark_case.json` as the complete field-level example; source cell references are included alongside benchmark technology values.

## Demolition cost convention

Source row 541 adds the demolition cost (`demolition_cost_fraction` × initial cost) to the
investment block without discounting. EN 15459-1:2017 (5.3.4.2 and Formula 7) refers disposal
costs to the starting year. The optional assumption `demolition_cost_discounting` selects the
convention:

- `"undiscounted"` (default): source row 541; reproduces the benchmark.
- `"end_of_period"`: EN 15459-1; each demolition cost is multiplied by `(1 + r)^-n`, with `r`
  the real discount rate and `n` the project lifetime.

Only T541, T558, T560, T562 and T564 change. On the benchmark, `end_of_period` lowers the global
cost from 728,102.84 to 717,050.00 EUR (−1.52 %). Results report the convention and each
technology's `demolition_discount_factor`. In `LCC_calculation.xlsx`, `Inputs!B21` is the same
switch (0 = source, 1 = EN 15459-1) and `Calculation!B27` holds the applied factor. The
Assessment pipeline does not set this key, so it keeps the source convention. The option is
cross-checked against the independent SMMI tool
(`SMMI_economic_models/3.Techno-economic tool/tests/test_compare_dt_lcc.py`).

## Replacements when product inflation equals the discount rate

The present value of the `N` replacements of a technology with lifetime `T` is the replacement
cost times `S = y + y² + … + y^N`, where `y = ((1 + g) / (1 + r))^T`, `g` is the product inflation
rate and `r` the real discount rate. Each term is one replacement: its price escalated to year
`kT`, then discounted to year 0. Source row 533 uses the closed form `S = y (y^N − 1) / (y − 1)`.

**Why it fails.** When `g = r`, `y = 1` for any lifetime. The numerator and denominator are both
0, so the formula is 0/0 and Excel returns `#DIV/0!`. Nothing is wrong with the cost itself.
Price escalation and discounting cancel exactly, every term of the sum is 1, and `S = N`. Close
to `y = 1` the closed form also loses digits, because `y^N − 1` and `y − 1` are each the
difference of two nearly equal numbers. The relative error is about `10⁻¹⁶ / |y − 1|`.

**What the module does instead.** It computes `d = y − 1` directly from the rates as
`expm1(T·(log1p(g) − log1p(r)))` and `y^N − 1` as `expm1(N·log1p(d))`. It returns
`S = (1 + d)·(y^N − 1)/d`, and the exact limit `S = N` when `d = 0`. For `y ≠ 1` this is the
source formula up to round-off: the benchmark is unchanged. The result also varies smoothly as
`g` approaches `r`. Earlier versions raised `LCCInputError` in this case.

In `LCC_calculation.xlsx`, column M of `Calculation` uses
`IF(ABS(B5^E−1)<1E−12, L·I, source formula)`, i.e. replacement cost × number of replacements at
the limit. The 1E−12 tolerance is used instead of an exact `=` test, because Excel compares
numbers at 15 significant digits.

## Provenance

Rates used in discounting/escalation must be greater than -100%, and derived
assessed sizes must be finite. A renovation-only case may use an empty technology
list; its CLI exports a header-only technology table. The historical DHW heat
pump benchmark keeps the source quantity 26 and per-unit factors. This is a
retained test input, not an inferred kW capacity or an independently validated
device count. Capacity-based future inputs require compatible unit factors.

From the prototype root, `python scripts/verify_assessments.py` checks standalone
source outputs and saved workbook comparisons. The root pytest command includes
this module's tests.

Benchmark source SHA-256: `379531a7c90bffe7818db93393cf7333fefdad780146833de98a0cd4a490d3da`. The input JSON records source cells and cached reference outputs. `tests/test_benchmark.py` compares the translated output cells with that frozen reference using `abs(Python − Excel) <= 0.000001 + 0.000000001 × abs(Excel)`.
