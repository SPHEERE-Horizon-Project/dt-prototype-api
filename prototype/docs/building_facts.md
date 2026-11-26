# Building facts: reference areas, U-values and envelope conductance

`dt-building-facts` writes one table of facts per project: the reference floor
area used by every intensity KPI, and the U-values and conductance of the
thermal envelope. It reads the project configuration and preprocesses the
inputs exactly as the solvers do, but runs no simulation.

```powershell
.\.venv\Scripts\python.exe runners/run_Building_facts.py --config configs/example.json --output outputs/facts_example
```

The installed command `dt-building-facts` takes the same arguments. The output
directory must not exist. It receives `building_facts.csv` and `manifest.json`
(software version, command, input hashes from `ProjectInputs.hashes()`, the
SHA-256 of the facts table and of the code that produced it).

## Table

Long form, one row per fact: `building_id, zone_id, fact_id, value, unit, source`.
A blank `zone_id` is the whole building; zone rows use the zone label
(`single`, `lower`, `middle`, `upper`, or the tabular `zone_id`). Identifiers
are text: read them with `dtype=str`.

| fact_id | Unit | Rows | Definition |
|---|---|---|---|
| `gross_floor_area_m2` | m² | building | Footprint area × number of floors |
| `net_floor_coeff` | – | building | GeoJSON `NetFloorCoeff`. When the property is absent the geometry reader applies 1 and `source` says so. Tabular input: derived as net ÷ gross, `source` starts with `derived` |
| `net_conditioned_area_m2` | m² | building, zone | Σ zone net floor area. Must equal gross × coefficient within 1e-6 relative, and the coefficient must lie in (0, 1]; otherwise the command stops |
| `area_<class>_m2` | m² | building, zone | Thermally exposed area of the class |
| `u_mean_<class>_W_m2K` | W/m²K | building, zone | Area-weighted mean U over exposed surfaces of the class |
| `u_max_<class>_W_m2K` | W/m²K | building, zone | Largest U over exposed surfaces of the class |
| `ua_envelope_W_K` | W/K | building, zone | Σ U × A over exposed surfaces |

Classes: `wall` is the opaque part of `ExtWall` and `window` its glazed part,
split by the envelope window-to-wall ratio as in every solver; `roof` is `Roof`;
`floor` is `GroundFloor`.

- U-values are `ConstructionSpec.u_value` (air to air, fixed surface films) and
  `WindowSpec.u_value`. The `floor` value includes the 0.7 ground-contact factor
  that all solvers apply: it is the effective value seen by the models, not the
  U of the floor construction alone.
- Surfaces with `boundary_condition = adiabatic` are excluded from areas, U
  statistics and conductance, as they are from the solvers' transmission terms
  ([adiabatic boundaries](adiabatic_boundaries.md)). The physical inventory in
  `Assessment` still counts them.
- `ua_envelope_W_K` equals the 5R1C transmission conductance `H_tr_op + H_tr_w`
  summed over zones; a test checks this for the five example buildings.
- A class with no exposed area has `area_<class>_m2 = 0` and no U rows. A
  missing statistic is left out, never written as zero.
- Zone rows add up to the building row for areas and conductance.

## Reference area

The net conditioned area is the SPHEERE "building floor area" and the
denominator of every intensity KPI (decision of 14 November 2026). Gross area
is footprint × floors on both geometry routes; for tabular input both values
come from `buildings.csv`, so the coefficient is derived and the identity is a
check that net does not exceed gross.

The GeoJSON and tabular routes give identical facts for the same buildings,
except the `source` text of the coefficient.
