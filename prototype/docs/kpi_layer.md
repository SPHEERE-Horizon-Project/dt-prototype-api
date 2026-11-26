# KPI layer: catalogue, settings and rules

`dt-kpi` computes key performance indicators from completed exports. It runs no
solver. Which KPIs exist, and how each is computed, is data in a catalogue file;
which sources and options apply to a project is data in a settings file. The
code holds a small number of rules and one reader per data stream.

```mermaid
flowchart LR
    CAT[kpi_catalogue.csv] --> ENG[engine]
    SET[kpi_settings.json] --> ENG
    FACTS[building_facts.csv] --> STR[stream readers: completeness checks]
    RUN[Energy_carriers run folder] --> STR
    STR --> ENG
    ENG --> RUL[pure rules: intensity, ratio, scaled]
    RUL --> K[kpis.csv]
    ENG --> C[coverage.csv: every catalogue row once]
    ENG --> P[postprocessing.json: hashes, conventions]
```

## Running it

```powershell
.\.venv\Scripts\python.exe runners/run_Building_facts.py --config configs/example.json --output outputs/facts_example
.\.venv\Scripts\python.exe runners/run_Energy_carriers.py --config configs/example.json --energy-config configs/energy_example.json --engine Monthly_SS --diagnostics core --output outputs/energy_example
.\.venv\Scripts\python.exe runners/run_KPI.py --settings configs/kpi_settings_example.json --output outputs/kpis_example
```

`dt-kpi --settings ... --output ...` is the installed form. The output directory
must be new. The facts must come from the same project configuration as the
energy run: the geometry input hash recorded in both manifests must agree.

## Catalogue (`configs/kpi_catalogue.csv`)

One row per KPI and variant; every one of the 70 codes of the SPHEERE KPI
catalogue (sheet `Synoptic_All_KPIs`) is present, with its name, family and
calculation method copied verbatim. `scripts/check_kpi_catalogue.py --synoptic
<workbook>` reports any code, name or family that differs from the workbook.

| Column | Meaning |
|---|---|
| `kpi_id`, `variant` | Unique pair. Variants separate definitions that give different numbers (for example imported or net) |
| `unit` | Unit of the value; `{currency}` is replaced by the currency of the energy run |
| `source_class` | `calculated`, `recorded` or `external` |
| `rule_kind` | One of `intensity, ratio, scaled, delta, exceedance, statistic, model_parameter, model_metric, mv, gap, payback, recorded, compliance`. This release implements the first three |
| `basis` | `simulated`, `measured` or `recorded` |
| `numerator`, `denominator` | `stream:column`, with an optional filter on identity columns: `service.annual:delivered_kWh[service=zone_heating|ahu_heating;carrier=electricity]` |
| `params` | JSON object: `factor`, `factor_setting` (a numeric settings field used as factor), `scopes` (`building`, `portfolio`), `group_by` (identity columns that split the result into boundaries), `boundary_id`, `monthly_status` |
| `status` | `active`, `deferred` (the note names the work package that activates it) or `future_release` (the note says why it is not planned) |

Streams: `energy.annual` (sum of the twelve rows of `energy_monthly.csv` per
building-year), `service.annual` (the same for `service_monthly.csv`, keyed by
service, technology and carrier), `energy.manifest` (installed PV power per
building), `facts` (building rows of `building_facts.csv`). Later work packages
add the others named in the plan.

## Settings (`kpi_settings.json`)

See `configs/kpi_settings_example.json`. Paths are relative to the settings file.
`select` is `"all"` or a list of `"KPI"` or `"KPI:variant"` names. `area_basis` is
`net_conditioned_area_m2`, the only reference area (decision of 14 November).
Each energy run names its folder, one `model` and the `representations` to use,
as in `scripts/postprocess_energy.py`; the same folder can be named several
times for several models. `carbon_price_per_kgCO2e` feeds EC6. Pairs,
assessment results, recorded KPIs, targets and the E12 options are described in
the next section. Sources that later work packages read (inverse runs, sensors,
comfort) are accepted only empty, so nothing named in a settings file is
silently ignored.

## Rules and conventions

| Rule | Value |
|---|---|
| `intensity` | factor × numerator ÷ net conditioned area (area > 0) |
| `ratio` | factor × numerator ÷ denominator on the same rows |
| `scaled` | factor × numerator |

- Portfolio rows are Σ numerator ÷ Σ denominator over the buildings of one run
  and year, never a mean of building ratios. A portfolio needs one model and
  resolution; mixed representations are listed joined by `|`.
- A zero denominator gives a blank value with status `undefined_zero_denominator`.
- A fact missing for a building (for example no exposed roof) gives a blank
  value with status `missing_fact`.
- Incomplete inputs stop the run: a building-year without twelve months, two
  model or representation alternatives for one building, building coverage
  different from the manifest cases, a missing area. Nothing is filled with zero.
- `coverage.csv` lists every catalogue row exactly once with one outcome:
  `computed`, `missing_stream` (a source or setting is absent; the reason says
  which), `not_selected`, `deferred`, `future_release`, `recorded_missing`, `failed`.
- Values are written with every digit (`repr`); read them with
  `float_precision="round_trip"` to recover them exactly.

## KPIs computed in this release

| KPI | Variants | Definition |
|---|---|---|
| E1 EUI | `imported_carriers` | Σ imported carrier energy ÷ area. On-site PV self-consumption and solar thermal are not included |
| E9 Self-consumption | `pv_self_consumption` | 100 × PV self-consumed ÷ PV generated. Monthly runs use the energy configuration's overlap factor: status `assumed_monthly_factor` |
| E13 Primary energy | `total`, `nonrenewable`, `renewable`, `net_total` | Primary energy of imported carriers ÷ area (exports not credited); `net_total` subtracts exported primary energy |
| E14 U-value | `wall`, `roof`, `window`, `floor` × `mean`, `max` | From `building_facts.csv`; building rows only. The floor value includes the 0.7 ground factor of the solvers |
| E15 SCOP / SEER | `scop`, `seer` | Annual generator output ÷ electricity delivered, per service and electric technology (`boundary_id` names them). A simulated seasonal ratio, not an EN 14825 bin-method value; auxiliaries excluded |
| E16 PV density | `pv_density` | 1000 × installed kWp ÷ area |
| C1 Operational carbon | `imported`, `net` | Carbon of imported carriers ÷ area; `net` subtracts exported carbon |
| EC1 Energy cost | `imported`, `net` | Energy cost ÷ area; `net` subtracts the export credit |
| EC6 Carbon cost | `imported` | Imported carbon × `carbon_price_per_kgCO2e` (= C1 × area × price), in the run's currency |
| R4 Grid dependency | `electricity` | 100 × grid electricity import ÷ gross electricity demand. Monthly runs carry `assumed_monthly_factor` |

Readings to confirm with the KPI owners. The catalogue text leaves room for
another number in these cases; each is stated in the row's notes:

- **R4**: "total energy demand" is read as the building's electricity demand
  (building-to-grid context). An all-carrier reading would give a different value.
- **E1**: delivered energy of imported carriers; ISO 52000 normalisation is not applied.
- **E15**: not an EN 14825 figure; heat-pump curves are polynomials in outdoor
  temperature, and gas or district-heat generators are excluded by the filter.

## Paired runs, assets, recorded values, E12, targets and compliance

Added on 15 November 2026 (WP3). Settings fields:

| Field | Meaning |
|---|---|
| `sources.pairs` | `[{"baseline": run_id, "alternative": run_id}]`. Savings are baseline − alternative, as in `postprocess_energy.py`. The pair must share sample, buildings, years, model, representation, resolution, thermal boundary, excluded services and weather file; otherwise the run stops |
| `sources.assessment` | `{"results": <dt-assessment output>, "assessment_id", "scenario_id", "operation_run"}`. Asset KPIs carry this scenario; payback uses the pair whose alternative has it; `operation_run` (optional) is the energy run whose operation C2 `with_operation` adds |
| `sources.recorded` | `recorded_kpis.csv` (columns in section 5 of the plan); example `configs/recorded_kpis_example.csv` (illustrative values) |
| `targets` | `targets.csv`; SPHEERE defaults in `configs/targets_spheere.csv`, all editable |
| `sources.reference_areas` | `reference_areas.csv`, an override of the net conditioned area (see Input workbook) |
| `renewable_share` | `methods` (`on_site_share`, `iso52000_rer`), `ambient_heat_technologies`, `k_exp` |

Rules and KPIs added:

| Rule | KPIs | Definition |
|---|---|---|
| `delta` | E3 `simulated_pair`, E13 `reduction`, EC1 `reduction` (percent); C4 `simulated_pair` (absolute) | 100 × (baseline − alternative) ÷ baseline, or baseline − alternative. A negative saving is kept; a percentage of a zero baseline is blank (`undefined_zero_baseline`) |
| `payback` | EC3 `simulated_pair` | Investment (asset rows `module=LCC; metric_id=investment_cost`) ÷ (baseline − alternative) annual net energy cost; no saving gives `no_payback` |
| `intensity`, `scaled` on `asset.results` | C3 (A1–A5 ÷ area), C2 `life_cycle` (all LCA stages ÷ study period ÷ area), C2 `with_operation` (plus annual imported carbon ÷ area), EC5 (global cost ÷ study period ÷ area), EC8 `capex` (investment ÷ area), CIR1 (MCI; portfolio weighted by mass) | Asset rows marked `missing` give a blank value with status `asset_result_missing` |
| `recorded` | 34 rows (classes D and E, plus E14 as-built, EC8 and CIR2 reductions, CON1 reduction, IEQ6 noise reduction) | Passed through from `recorded_kpis.csv` after checking the unit, the date and the status (`complete` or `provisional`). No row gives `recorded_missing` |
| `renewable_share` | E12 `on_site_share`, `iso52000_rer` | See below |
| `compliance` | E1 `nzeb_level`, C1 `zemb_level` | 1 when every condition meets its threshold, else 0 |

**E12.** `on_site_share` = (PV self-consumed + solar thermal used) ÷ (imported
carriers + PV self-consumed + solar thermal used) × 100. `iso52000_rer` =
E_P,ren ÷ (E_P,ren + E_P,nren) × 100, with E_P,ren = imported renewable primary
energy + PV self-consumed + solar thermal used + ambient heat (on-site terms with
factor 1), E_P,nren = imported non-renewable primary energy. Ambient heat is the
positive part of generator output − delivered energy of the heating and DHW
services whose technology is listed in `ambient_heat_technologies`; cooling is
not counted. With an empty list the ratio carries `no_ambient_heat_declared`.
Exported energy is not credited: `k_exp` other than 0 is refused, because the
export treatment of EN ISO 52000-1 has not been checked against the standard
text. A method not listed in `methods` is `not_selected`.

**nZEB and ZEmB.** Following the SPHEERE comparison workbook ("no separate
indicator added"), they are derived rows of E1 and C1. Their conditions are
catalogue data: nZEB = E1 `imported_carriers` and E12 `iso52000_rer`; ZEmB = C1
`imported`, E1 `imported_carriers` and E12 `iso52000_rer`. Thresholds are
national and are not in the defaults; enter them in `targets.csv` with the
variant `<level>:<KPI>:<variant>`, for example:

```csv
kpi_id,variant,scope,comparator,value,value_high,unit,source,note
E1,nzeb_level:E1:imported_carriers,all,<=,60,,kWh/m2/yr,national nZEB rule,example value
E1,nzeb_level:E12:iso52000_rer,all,>=,50,,%,national nZEB rule,example value
```

A condition without a value gives 0 with status `condition_missing`; without a
threshold, 0 with `condition_threshold_missing`.

**Targets.** `scope` is `building`, `portfolio` or `all`; `comparator` is `<`,
`<=`, `>`, `>=` or `between` (inclusive, with `value_high`). The unit must equal
the KPI unit. `target_met` is `true`, `false`, or blank when the value is blank.

## Comfort KPIs (PMV, adaptive comfort, overheating, contracted band)

Added on 15 November 2026 (WP5). Comfort is switched on in the settings:

```json
"comfort": {"enabled": true, "met": 1.2, "clo": {"heating_season": 1.0, "cooling_season": 0.5},
            "air_speed_m_s": 0.1, "occupied": {"weekday": [8, 18], "weekend": null},
            "pmv_band": [-0.3, 0.3], "overheating_threshold_C": 26, "heating_season": [288, 120],
            "contract_band_C": [20, 26], "weather_epw": "<the weather file of the runs>"}
```

With `{"enabled": false}` the comfort rows are `not_selected` and nothing else is
needed. `contract_band_C` (IEQ7) and `weather_epw` (IEQ2) are optional; without them
those rows report `missing_stream`. The `Comfort` sheet of the input workbook
compiles to this block (without `weather_epw`).

| KPI | Source | Value |
|---|---|---|
| IEQ1 `pmv_hours`, `pmv_hours_sensor` | Simulation / sensors | Occupied hours with PMV outside `pmv_band`, h/yr |
| IEQ2 `adaptive_exceedance` | Simulation | % of occupied hours outside EN 16798-1 category II (the existing `Dynamic_RC.postprocessing.comfort` functions) |
| IEQ4 `hours_above_threshold`, `..._sensor` | Simulation / sensors | Occupied hours with operative temperature above `overheating_threshold_C` |
| IEQ7 `contract_fulfilment` | Sensors | % of occupied hours with operative temperature inside `contract_band_C` |

- **PMV** is computed by a native ISO 7730 kernel (`postprocessing/comfort_pmv.py`),
  checked against `pythermalcomfort` 4.8.1 through a fixture made in a separate
  environment ([validation fixtures](../scripts/validation/README.md)). Hours whose
  inputs lie outside the ISO 7730 ranges (or |PMV| > 2) are not evaluated and lower
  `coverage`. The settings air speed is used as the relative air speed of ISO 7730,
  and clothing is not adjusted for activity; the heating-season clothing value applies
  on the days of `heating_season`.
- **Simulated series** are read from `thermal_dynamic.csv` of Dynamic_RC energy runs,
  located with `output_component` as the energy workflow names its folders; zones
  come from the zone rows of `building_facts.csv`. Monthly runs give no comfort rows.
- **Sensor series**: registry `sources.sensors` (`sensors.csv`, see the input
  workbook) and one file per series with `time, value, quality`. Only `ok` values are
  used, averaged per clock hour; gaps are not filled and lower `coverage`. Time stamps
  need a UTC offset, or a time zone in which they are unambiguous (a fixed-offset zone
  such as `Etc/GMT-1`, the standard time also used by the simulation): local times
  that do not exist or repeat at a daylight-saving change are refused. Without a
  radiant temperature series, radiant = air temperature (status `tr_assumed_equal_ta`).
- **Rows**: one per zone, one per building (zone values weighted by zone net area)
  and one per portfolio (buildings weighted by area). `coverage` is evaluated occupied
  hours ÷ occupied hours; below 1 the status says `partial_coverage`.
- Occupied hours are local clock hours: weekday range Monday to Friday, weekend range
  on Saturday and Sunday (`null` = unoccupied).

### Overheating (R1, TM52) and thermal autonomy (R2) in free-running runs

Added on 15 November 2026 (WP13). These rows use only **free-running** Dynamic_RC runs:
the project sets `dynamic.heating_max_power = 0` and `dynamic.cooling_max_power = 0`
(with `plants = false`), so the ideal heating and cooling deliver nothing, as in the
BESTEST free-float cases. Without such a run the rows report `missing_stream`. Both
need `comfort.weather_epw` (the running mean outdoor temperature).

| KPI | Value, per zone; building = worst zone |
|---|---|
| R1 `tm52` | Number of CIBSE TM52 criteria failed (0 to 3); two or more means overheating |
| R1 `tm52_hours_exceedance` | Criterion 1: hours with ΔT ≥ 1 K, % of occupied hours (limit 3 %) |
| R1 `tm52_daily_weighted_exceedance` | Criterion 2: largest daily W_e = Σ max(ΔT, 0) × h over the occupied hours of a day (limit 6) |
| R1 `tm52_upper_limit` | Criterion 3: largest ΔT (limit 4 K) |
| R2 `thermal_autonomy` | % of occupied hours of the year inside EN 16798-1 category II (the complement of IEQ2 on the same run); building = area-weighted mean |

TM52 is evaluated on the occupied hours from 1 May to 30 September. T_max = 0.33 T_rm
+ 21.8 °C (category II upper limit), with T_rm the running mean of IEQ2 (α = 0.8)
limited to 10–30 °C; ΔT = T_op − T_max rounded to the nearest whole degree, halves up.
The TM52 text is not among the project documents; the criteria follow the published
TM52 (2013) and are listed for confirmation in the WP13 evidence.

## Inverse-model and M&V KPIs

Added on 15 November 2026 (WP8). Inverse runs (`dt-inverse-models` output folders)
are named in the settings with a role:

```json
"inverse_runs": [
  {"run_id": "fit", "results": "<fit run>", "role": "fit"},
  {"run_id": "report", "results": "<evaluate or predict run on the reporting period>", "role": "reporting", "baseline": "fit"},
  {"run_id": "normal", "results": "<predict run under normal-year weather>", "role": "normalisation", "baseline": "fit"}
],
"mv": {"confidence": 0.95, "t_convention": "two_sided", "autocorrelation": "sub_monthly",
       "emission_factor_kgCO2e_per_kWh": 0.25, "energy_price_per_kWh": 0.2, "currency": "EUR",
       "metered_to_heat_factor": 0.9}
```

A reporting or normalisation run must have used the fit run's saved models (same
model-index hash), the same clock and the same series identities (building, carrier,
meter boundary); the run must be complete. Artifact hashes are checked against
`model_index.json`.

The `basis` of each of these rows is the `source_type` (`simulated` or `measured`) of its
series in the manifest of the run the row comes from: the fit run for E4 `inverse_fit*`,
E5, E6 and its own OR5 rows, the reporting or normalisation run for E2, E3, C4, EC4, R5
and the OR5 rows of a reporting run. A simulated baseline with a measured
reporting period is accepted, and its rows show which part is which. The catalogue's
`measured` is only the default of the row; a series without a `source_type` stops the
calculation. (Since 16 November 2026; before, every inverse row said `measured`.)

| KPI | Value |
|---|---|
| E4 `inverse_fit`, `inverse_fit_nmbe` | CV(RMSE) and NMBE per split (`period`) and resolution from `metrics.csv` |
| E5 `metered_energy_basis` | 5p_monthly heating slope × 1000 ÷ 24, W/K of metered energy |
| E5 `heat_basis` | The same × `metered_to_heat_factor` (useful heat per unit metered energy, for example a boiler efficiency or a heat-pump SCOP) |
| E6 `heating_change_point` | 5p_monthly heating change point |
| OR5 `normalised_residual` | Residual ÷ standard deviation of the training residuals, per non-training interval (`period` = interval start) |
| E2 `mv` | Σ predictions of the normalisation run (normalised metered energy) |
| E3 `mv` | 100 × (Σ predicted baseline − Σ observed) ÷ Σ predicted baseline on the common eligible reporting support |
| C4 `mv`, EC4 `mv` | Savings × emission factor, savings × energy price, over the reporting period |
| R5 `g14_2023`, `g14_2023_absolute` | Savings uncertainty after Guideline 14-2023 Annex B |

**R5.** Without autocorrelation, Equation B-28: ΔE/E = 1.26 · t · [MSE · (1 + 2/n) · m]^0.5
÷ (m · Ē_base,n · F); absolute, Equation B-33: 1.26 · t · (Ē_base,m ÷ Ē_base,n) ·
[MSE · (1 + 2/n) · m]^0.5. For sub-monthly data (default `autocorrelation =
sub_monthly`), Equations B-30 to B-32: n′ = n(1 − ρ)/(1 + ρ) replaces n, MSE′ =
Σ(Y − Ŷ)² ÷ (n′ − p), t has n′ − p degrees of freedom. ρ is the lag-1 Pearson
correlation of the training residuals; ρ ≤ 0 gives no correction. `sub_monthly_rho_0_5`
applies the correction only when ρ ≥ 0.5 (the annex allows ignoring it below), `never`
disables it. p counts the intercept and each active slope of the 5p_monthly model (the
annex treats change points as known); for other backends p is not known and R5 reports
`parameter_count_unknown`. The Student-t quantile is native (no scipy) and checked
against scipy.

**t convention, to confirm.** The annex example (Table B-1) uses t = 2.634 for "95 %"
with 10 degrees of freedom. That is t(1 − α/4), i.e. Excel's `TINV(0.025, 10)` and a
two-sided 97.5 % interval; the usual two-sided 95 % value is 2.228. `t_convention =
two_sided` (default) uses t(1 − α/2); `annex_b_example` reproduces the annex: 77.8 units
and 34 % (65.8 units and 28.6 % with the default).

## Performance gap: forward run against measured energy (E11, C5, E4)

Added on 15 November 2026 (WP10). `dt-align` (`runners/run_Align.py`) joins the
monthly results of one energy run (one model and representation, normally simulated
with the measured-year weather of `dt-weather-from-measured`, see
[measured weather](measured_weather.md)) with measured series, month by month on the
same carrier and meter boundary, and writes `aligned_monthly.csv`. An unfilled
alignment configuration is `configs/align_measured_template.json` (energy run, meter
readings and series metadata to replace). The KPI settings name the alignment folders:

```json
"alignments": [{"run_id": "gap", "results": "<dt-align output folder>"}]
```

Measured series use the interval contract of the inverse layer (`series_id,
interval_start, interval_end, energy_kWh`, optional `quality`) and the same series
metadata (`source_type, source_id, building_id, carrier, meter_boundary_id`). A series
is compared with the simulated column of its boundary:

| carrier, meter boundary | simulated column |
|---|---|
| electricity, `electricity_grid_import` | `grid_import_kWh` |
| electricity, `electricity_grid_export` | `grid_export_kWh` |
| electricity, `electricity_gross_consumption` | `gross_electricity_kWh` |
| electricity, `pv_generation` | `pv_generation_kWh` |
| natural_gas, `natural_gas_import` | `imported_natural_gas_kWh` |
| district_heat, `district_heat_import` | `imported_district_heat_kWh` |
| other_fuel, `other_fuel_import` | `imported_other_fuel_kWh` |

A useful-demand column (zone or AHU heating or cooling, DHW) against a meter is
refused. A measured interval must lie inside one month of the clock's time zone (no
prorating); a month is aligned when valid intervals cover all its hours. The simulated
months are local standard time of the run's weather file; with a civil or UTC clock the
month boundaries differ by the offsets recorded in the alignment manifest.

| KPI | Value, per building and boundary over the aligned months |
|---|---|
| E11 `annual_eui` | (Σ simulated − Σ measured) ÷ Σ simulated × 100; the reference area cancels |
| C5 `annual` | The same with operational carbon, summed over the building's import boundaries, each carrier at the carbon factor of the run's energy configuration |
| E4 `forward_vs_measured`, `forward_vs_measured_nmbe` | Guideline 14-2023 Eq. 4-4 and 4-5: CV(RMSE) = [Σ(m − s)² ÷ (n − p)]^0.5 ÷ m̄, NMBE = Σ(m − s) ÷ ((n − p) m̄), p = 1 (section 4.2.11.3, calibrated simulation); the guideline's limits for monthly data are 15 % and ±5 % |

`coverage` is aligned months ÷ 12; fewer than 12 gives status `partial_year`. The
`basis` of these rows is the series' `source_type`, so a test with simulated "meters"
says `simulated`.

## Input workbook

`data/examples/KPI_inputs.xlsx` holds the tables that people enter: sheets
`Recorded_KPIs`, `Targets`, `Reference_areas`, `Scenarios`, `Sensors`, `Meters`,
`Comfort`, plus `Fields` (every column with kind, choices and meaning, generated)
and `Guide`. Each table sheet has the CSV column names in row 1 and one record per
row, so it maps one to one onto a web data table.

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[kpi-inputs]'
.\.venv\Scripts\python.exe runners/run_KPI_inputs.py --workbook data/examples/KPI_inputs.xlsx --output outputs/kpi_inputs
```

The command (`dt-kpi-inputs`) writes `recorded_kpis.csv`, `targets.csv`,
`reference_areas.csv`, `scenarios.csv`, `sensors.csv`, `meters.csv` (only the
non-empty ones), `comfort.json` and a manifest with the workbook hash. Formulas,
error values, renamed headers, values outside the table and identifiers typed as
numbers are rejected; the template formats identifier columns as text. The
compiled recorded KPIs, targets and reference areas are checked with the readers
`dt-kpi` uses; on any error nothing is left in the output folder. Name the files in
the KPI settings: `sources.recorded`, `targets`, `sources.reference_areas`, `sources.sensors`.
`scenarios.csv`, `sensors.csv` and `meters.csv` are contracts for the platform and
for the sensor (WP5) and measured-energy (WP10) work packages; `comfort.json` is
the `comfort` settings block used from WP5.

`Reference_areas` is an override of the net conditioned area. When both it and
`building_facts.csv` are given they must agree within 1e-6 relative, or the run
stops. Given alone, the reference areas feed the intensities; envelope KPIs (E14)
then report `missing_stream`.

The template is rebuilt from the reader's column definitions with
`python scripts/build_kpi_input_workbook.py --output <file> [--examples]`;
`--examples` fills it from the example files in `configs/` and `data/examples/`,
and a test compiles it back and compares it with them.

## Checks

- `tests/test_kpi_workbook.py`: the example workbook compiles back to the
  hand-written example files; formulas, renamed or extra columns, invalid cells,
  duplicates and comfort errors are rejected; the reference-area override agrees
  with the facts or stops the run; a missing openpyxl gives the install hint.
- `tests/test_kpi_layer_wp3.py`: hand-calculated E12 with a heat pump (and
  without declared heat pumps), paired savings and their rejections, asset KPIs,
  payback, recorded rows and their rejections, targets at boundary values, and
  compliance (met, not met, missing condition, missing threshold).
- `tests/test_kpi_layer.py`: hand-calculated values of every rule and active KPI
  on a synthetic two-building run; rejections of malformed catalogue rows,
  settings and incomplete tables; equality with `scripts/postprocess_energy.py`
  for grid import and its intensity (1e-12).
- `scripts/verify_kpis.py --settings ... --kpis ...`: recomputes the calculated
  energy KPIs, E12 and the paired savings by a separate path that reads
  `energy_annual.csv`, `service_annual.csv`, the manifest and the facts directly,
  and compares every row. Asset, recorded and compliance rows are checked by the
  hand-calculated tests only.

The AQI of the SPHEERE proposal (sheet `Foglio1` B16–C16 and `Foglio2` F15) is
named but not defined in any project document. IEQ3 and the SPHEERE AQI are
therefore `future_release` until the formula is supplied.
