# Floor groups, independent zones and collapsed models

GeoJSON supports explicit `Zone Count` (JSON integer 1, 2 or 3;
`zone_count` is an alias), independently of end-use differences. Three
residential groups remain three zones even with identical schedules. There
must be at least as many floors as zones.

| Zone Count | Floor groups | Six-storey example |
|---|---|---|
| 1 | `single`: all storeys | 6 |
| 2 | `lower`: ground; `upper`: all remaining storeys | 1 + 5 |
| 3 | `lower`: ground; `middle`: all intermediate storeys; `upper`: top | 1 + 4 + 1 |

For three storeys the middle contains one floor. For N > 3 it represents N-2
floors with their complete areas, volumes, walls and internal surfaces. No
representative-floor multiplier is hidden. Extrusion assumes equal floor plates
and storey heights. Example feature properties, beside a projected-metre polygon:

```json
{
  "id": "building_001", "Name": "Building 001", "Floors": 6, "Height": 18,
  "Zone Count": 3, "End Use": "residential", "Lower End Use": "services",
  "Middle End Use": "residential", "Upper End Use": "residential",
  "Envelope": "1981-1990"
}
```

The main `End Use` is the fallback for unassigned active groups. Optional
`NetFloorCoeff` in (0,1], default 1, sets conditioned net/gross floor area, not
air volume. Add existing systems/renewable properties as appropriate. Top owns
roof; bottom owns ground; middle owns neither. Wall vertices use actual group
base/top elevations, including courtyard/multipolygon edges, so detailed shading
can distinguish low and high receivers. There is one roof/renewable system.

The cadastral preprocessor preserves deliberate `Zone Count`/`zone_count` and
recognized ground/middle/upper end uses, recording the zoning reason. It never
infers three zones from storey count alone. Unknown explicit group uses fail.

## Interface mass and compatibility

Zones remain independent: no interzone conduction or airflow is introduced,
even with different adjacent setpoints. Explicit grouping retains storage mass
at uncoupled interfaces: `IntCeiling` below and `IntFloor` above, with no outdoor
heat-loss boundary. Within-group floor/ceiling areas remain included. For N
storeys and footprint A, total `IntFloor` is A(N-1), and likewise `IntCeiling`,
for each explicit zone count. These are two faces of physical slabs, not two
separately purchasable slabs in LCA/inventory accounting.

Equal aggregate surface area does not imply equal demand or identical effective
network parameters after redistribution/collapse: solvers retain their own
capacity formulas and approximations. This is geometric mass conservation, not
a claim of equivalence between zone representations.

Without `Zone Count`, the original automatic rule, order and interface-mass
omission remain unchanged. This preserves the supplied five-building fixtures.
Adding explicit `Zone Count: 2` to an old two-zone case can change thermal mass;
it is a declared modelling change, not an input-format discrepancy. Generate
both formats from the same feature/convention for a valid route comparison.
Tabular zone floors must sum to building floors. Tables preserve thermal inputs,
not original polygon coordinates. The generator writes their rows automatically.

Envelope and system assignments remain building-wide; schedules can differ per
group. No zone-specific construction/HVAC dispatch contract is introduced.
Compatibility accessors use the first zone; new code should select zones
explicitly or use aggregate areas. `zone_count` controls geometry; `zone_mode`
controls monthly sum/collapsed alternatives. The explanations below refer to
the retained historical comparison, with the same meanings for three zones.
Dynamic building temperature/humidity diagnostics retain their existing
arithmetic aggregation across zones. Do not interpret those as volume-weighted
observations when group sizes differ; use the individual-zone outputs.

The same distinction applies to Monthly_SS_VBDD: solve each independent zone then sum,
or conserve monthly heat-loss moments/gains/capacity and solve a collapsed
alternative. `native_single_zone` remains distinct from `single_zone_collapsed`.
`Dynamic_RC` and `Monthly_SS` reference cases use the native topology. In the
[shared energy layer](<shared_energy_layer.md>), services are converted at the
building plant after zone summation; PV and grid exchange belong to one building
meter. Zone-service reports expose allocations, not separate zone PV meters.
The [current workbooks](<workbook_instructions.md>) retain individual-zone thermal
formulas and separate zone-sum/collapsed energy rows.

| Label | Input meaning | Calculation |
|---|---|---|
| Monthly_SS_simplified single zone | Native one-zone building | One Monthly_SS_simplified case; no second-zone input |
| Monthly_SS_simplified collapsed | Complete multi-zone building mapped to one equivalent zone | Combine physical and operating inputs, then solve once |
| Monthly_SS_simplified zone sum | Actual independent zones retained | Solve each zone independently and add demands |

Test buildings 1–4 have two zones. Test building 5 is natively single-zone and is not collapsed even when shown in the same comparison column. CSV `representation` fields make this explicit.

The independent single-zone execution check removes both `Lower End Use` and
`Upper End Use` from a copied Test building 5 input while preserving
`End Use=services` and all physics. Both Dynamic_RC networks, Monthly_SS routes
and Monthly_SS_simplified reproduce the prior outputs. This behavior is retained
in the current regression suite; the dated verification artifact remains in
the user's backup.

The legacy automatic parser generates a second zone only when a nonempty lower
end use differs from upper/main use and the building has at least two floors.
Explicit `Zone Count` overrides that rule. No dummy zone is required.

The mapper preserves `two_zone_to_single_zone` for two-zone collapses and uses
`multi_zone_to_single_zone` for three zones. Deleting groups is not a collapse.
CLI `--zone-mode collapsed` maps the complete input; `sum` retains independent
solves; `both` saves both alternatives.

The existing engines use independent zones, not coupled multi-zone airflow/heat transfer. That limitation is unchanged.

See [parametric setup and sequential runs](<parametric_sequential_runs.md>) and
[comparison test expectations](<sequential_validation.md>).
