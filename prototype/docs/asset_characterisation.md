# Spreadsheet input for asset LCC, LCA and MCI

Use [Asset_characterisation_inputs.xlsx](<../data/examples/Asset_characterisation_inputs.xlsx>)
for a project and [Asset_characterisation_example.xlsx](<../data/examples/Asset_characterisation_example.xlsx>)
to see populated, independently verifiable benchmark tables. The template lists
the 16 current catalogue asset types, including the opaque envelope components (facade, roof, basement), glazing, heat pumps,
storage, BACS, terminals, PV and solar thermal. It leaves project prices, impact
factors and material data blank. These are supplied by the user, not a built-in
pricing/EPD database.

The existing [quantity input workbook](<../data/examples/Asset_quantity_inputs.xlsx>)
answers **how much is assessed**. The new characterisation workbook answers
**what cost, life, environmental factor or circularity data describes that asset**.
The [quantity guide](<asset_quantities.md>) remains the owner of automatic sizing.

## Tables and input ownership

| Sheet | One row represents | Main inputs |
|---|---|---|
| Assets | One physical asset, or an explicitly scoped allowance | Exact ID/category, action, base quantity, sizing factor, unit, basis and LCC/LCA/MCI selection |
| LCC | One selected asset's cost characterisation | EUR per quantity, service life, replacement fraction, annual maintenance fraction and source |
| LCA | One asset/indicator factor; `@renovation` is the separate one-off allowance | Indicator, result unit, quantity unit, factor, life, factor basis, lifecycle boundary and source |
| MCI_Materials | One material within one selected asset | kg per asset quantity, recycled/reused input, collection/recycling efficiencies, life and use-intensity references |
| MCI_Scores | One already-assessed component score | kg per asset quantity, MCI and source; alternative to the material route |
| Fuel_Factors | One baseline fuel definition | LHV per declared fuel unit, primary-energy factor, carbon factor and source |
| Project | One assessment and exact building ID | Study period, currency/price year, lifecycle assumptions, selected MCI route and explicit annual energy/baseline inputs |
| Fields | One field definition | Units, domains and normalized field names; reference only |
| Guide | One workflow instruction | Filling order, sources, limits and execution; reference only |

Amber cells are editable inputs. Selection flags are 0/1. Percentages are stored
as fractions: 5% is 0.05, and an MCI of 77.5% is 0.775. Sources, quantities and
boundaries belong in their named columns. Enter numeric values as numbers,
not strings such as `100 EUR/kW`. Literal formulas and Excel errors are rejected
in input cells; Python does not read formula caches or status previews.

Keep the row-6 headings and Project parameter rows unchanged. Add literal rows
using the Excel tables; the reader accepts appended rows beyond the initial
formatted slots. One workbook describes one assessment/building. Separate
workbooks can describe different buildings or design alternatives.

## Fill a project workbook

1. In **Project**, enter the assessment and exact building IDs, description and
   `data_context=project`. Keep IDs as text: `001` and `1` are different.
2. In **Assets**, select the physical assets with the LCC/LCA/MCI flags. Remove
   unused rows or set their three flags to zero. Do not count a reversible heat
   pump as two assets solely because it serves heating and cooling.
3. Enter base quantity and positive sizing factor, or leave both blank and
   import a matching resolved quantity CSV. Supply scope action and source;
   those can also be inherited from a complete matching CSV.
4. Fill **LCC** and **LCA** for the assets selected for those modules. Complete
   the active Project assumptions and source columns. Real-project LCC inputs
   need an explicit price year; the existing standalone equations use EUR.
5. Choose Project `mci_mode=materials` or `scores`, then fill that table for
   selected MCI assets. Blank inactive characterisation does not block the
   selected route. Supplied malformed values are still rejected.
6. Run the reader. Inspect `manifest.json` for missing inputs before calculation.
   A blank is unavailable, not zero. Explicit zero remains a known value.

The catalogue template uses m2 for areas, thermal kW for rated generators and
terminals, DC kW for PV, usable kWh for batteries and L for contained tank water.
Review each Quantity basis, particularly BACS and shared devices. A price or
factor per device cannot be applied to kW, and a per-m3 value cannot be relabelled
per litre. No unit conversion, device count or mass-density inference is hidden.

## Run and export

Install the optional reader dependency and updated console entry point:

```powershell
python -m pip install -e '.[asset-inputs]'
python runners/run_Asset_characterisation.py --inputs data/examples/Asset_characterisation_inputs.xlsx --output outputs/my_characterisation
```

The blank template intentionally reports incomplete inputs. Fill a project copy
and select a new output directory for each run. Existing output directories are
never overwritten. The runner also has the installed name `dt-asset-characterisation`.

To reuse quantities already prepared with the existing resolver:

```powershell
python runners/run_Asset_quantities.py --inputs data/examples/Asset_quantity_inputs.xlsx --catalogue configs/asset_catalogue.json --config configs/example.json --output outputs/my_quantities
python runners/run_Asset_characterisation.py --inputs my_characterisation.xlsx --quantities outputs/my_quantities/resolved_asset_quantities.csv --output outputs/my_characterisation
```

Set the characterisation Project IDs to match that CSV and select only asset IDs
actually present there. Keep Base quantity and Sizing factor blank to inherit
them. Existing literal values must agree. The join checks exact assessment,
building and asset identity, category, unit, action and the assessed-quantity
equation. It never applies a sizing factor twice or matches `001` to `1`.
Unselected workbook rows do not require quantity records.

The output contains normalized JSON and CSV tables, an input-hashed manifest and
`lcc_case.json`, `lca_case.json` and/or `mci_case.json` for modules whose selected
input coverage is complete. Missing fields are listed by module and asset.
An incomplete preparation exits with code 2. Invalid inputs fail rather than
silently producing zeros. Input completion is not a certification of the design,
factor accuracy, coverage of undeclared assets or calculation validity.

## Calculate with the existing standalone methods

For a complete workbook, `--calculate` additionally executes the unchanged
standalone calculators and writes separate `*_results.json` files:

```powershell
python runners/run_Asset_characterisation.py --inputs data/examples/Asset_characterisation_example.xlsx --output outputs/characterisation_benchmark --calculate
```

This works from the source checkout, including its `standalone/` directories.
An installed package without those independent tools can still export their
portable JSON inputs. Incomplete workbooks are not calculated. If a backend
rejects a documented source-formula condition, the manifest records a failed
calculation and retains the exported inputs. No source formula is silently fixed.

The example preserves all existing LCC/LCA benchmark values and the independent
MCI building benchmark. Its device-count units deliberately remain `unit`.
It is not one matched real-building design or a recommendation for capacities,
prices or factors. Its original price year is unknown; `legacy_benchmark`
explicitly preserves that missing provenance instead of inventing a year.
The material table contains the existing component worked examples as the
alternative route; the default score route reproduces building MCI 0.49675.

## Calculation boundaries that matter

- Assessed quantity is base × factor, used once. MCI physical mass is kg per
  declared quantity × assessed quantity, then mass-weighted. m2/kW/L are not mass.
- LCA factors are per installation, with a declared lifecycle boundary. The
  existing LCA calculator repeats installations according to study/service life.
  Whole-study totals must not be entered as per-installation factors. Keep one
  factor per asset/indicator, consistent result unit/boundary, and one service
  life for an asset. Additional indicators are allowed by adding consistent rows.
- Every selected LCA indicator needs an explicit `@renovation` row. This is a
  separate one-off factor per **net floor m2**, applied once by the existing
  method. Enter a sourced zero when no additional allowance applies. Avoid
  duplicating work already assessed in the asset rows or renovation-area allowance.
- Standalone LCC includes annual electricity operation and baseline bill savings.
  Its global result is not a solver-independent asset-only total to add again
  to operating energy costs. LCC's source equal product/discount-factor restriction
  and LCA's documented fuel-fired DHW formula limitation remain unchanged.
- MCI covers only explicitly selected physical assets. Positive mass is required;
  zero-quantity assets contribute no physical mass. No building MCI is defined
  for an empty positive-mass selection. The material and score routes are alternatives.
- These tables do not set HVAC capacities, change thermal calculations or update
  energy-carrier efficiencies. Annual energy fields are explicit scenario inputs;
  record the selected solver/result source rather than inventing a default join.

## Relationship to Assessment and the pipeline

`run_Assessment.py` still imports completed whole-asset result rows under the
[existing result contract](<assessment_integration.md>). Raw prices/factors/material
inputs are not that CSV and must not be passed as `asset_results`. This new runner
prepares and optionally executes the independent calculator inputs; it does not
automatically convert their project totals into per-asset Assessment rows or add
lifetime totals to annual operating results. The existing pipeline behaviour and
scientific algorithms are unchanged.

Tests cover workbook reading and formula/ID rejection; missing versus zero;
unit, scope, identity and quantity joins; duplicate keys; fraction/mass domains;
optional module selection; and numerical equivalence with the original LCC/LCA
and MCI benchmarks. The new workbooks are also checked in native Excel and
visually reviewed without changing the six frozen thermal verification workbooks.
