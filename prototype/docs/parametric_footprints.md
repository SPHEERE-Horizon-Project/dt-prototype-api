# Simplified footprints and general GeoJSON geometry

Use a compact setup to generate **rectangle, L, H, T, U or courtyard** floor
plates. Use original GeoJSON polygons for other footprints, irregular sites,
holes or multipolygons. Both routes feed the existing shared preprocessing and
forward methods; no additional thermal solver is introduced.

Follow the [main walkthrough](<parametric_sequential_runs.md>) for installation,
library choices, result interpretation and sequential execution. This page
defines the shape parameters and supplies runnable shape-specific examples.

![The six supported footprints at equal occupied floor-plate area](<images/parametric_footprints.svg>)

## Area and dimension conventions

`footprint_area_m2` is the occupied floor-plate area, **excluding open cut-outs
and the courtyard hole**. It is before `net_floor_coeff`. Roof and ground
boundaries cover that same occupied plate. A void has no floor, roof, conditioned
volume or renewable collection area. Its surrounding walls remain external
walls. Floors repeat the same plate throughout the building height.

`aspect_ratio` is unrotated bounding-box length / depth. For rectangles this is
the previous length/width convention. The two additional proportions are:

| Parameter | Meaning | Default |
|---|---|---|
| `shape` | `rectangle`, `L`, `H`, `T`, `U`, `courtyard`; case insensitive | `rectangle` |
| `wing_width_fraction` (`p`) | Vertical-wing or stem width along x / bounding-box length | 0.25 for nonrectangles |
| `wing_depth_fraction` (`q`) | Horizontal-bar depth along y / bounding-box depth | 0.25 for nonrectangles |

Before rotation, x increases rightward and y upward. These are plan-coordinate
directions. `orientation_deg` applies the existing positive mathematical rotation
to the complete footprint, including any hole.

| Shape | Plan arrangement | Valid p | Valid q | Occupied fraction f of bounding box |
|---|---|---|---|---|
| Rectangle | Entire box | Omit | Omit | 1 |
| L | Left vertical wing and bottom horizontal bar | 0 < p < 1 | 0 < q < 1 | p + q - pq |
| T | Centred vertical stem and top horizontal bar | 0 < p < 1 | 0 < q < 1 | p + q - pq |
| U | Equal left/right wings and bottom bar; opens toward +y | 0 < p < 0.5 | 0 < q < 1 | 2p + (1 - 2p)q |
| H | Equal left/right wings and centred horizontal bridge | 0 < p < 0.5 | 0 < q < 1 | 2p + (1 - 2p)q |
| Courtyard | Closed ring with centred rectangular hole | 0 < p < 0.5 | 0 < q < 0.5 | 1 - (1 - 2p)(1 - 2q) |

For occupied area A and aspect ratio r, bounding-box length is
`sqrt(A*r/f)` and depth is `sqrt(A/(r*f))`. Actual vertical-wing width is
`p*length`; actual horizontal-bar depth is `q*depth`. For example, the supplied
U footprint has A=300 m2, r=4/3 and p=q=0.25: its bounding box is approximately
25.298 × 18.974 m, with 6.325 m wide side wings and a 4.743 m deep bottom bar.
Its occupied plate remains 300 m2.

This area-based convention makes equal-floor-area shape comparisons explicit.
Do not also prescribe independent outer lengths that contradict the chosen area
and proportions. The current catalogue uses symmetric H/T/U/courtyard shapes;
unequal wings, offsets and bespoke cut-outs can be drawn in GeoJSON.

Wing parameters on a rectangle are rejected because they would be ignored.
Nonfinite values, closed/collapsed openings and generated wings, openings or
edges below 1e-6 m are rejected. Shape controls require a parametric `building`
recipe; they cannot silently reshape an existing surveyed dataset.

## Prepare and run one shape

The supplied [shape setup](<../configs/parametric_shapes_example.json>) defines
that U footprint, six 3 m storeys and three independent vertical groups. It uses
the same illustrative construction, schedule and shared-system libraries as
the introductory rectangle. Copy it to an unused file alongside it in `configs/`
to change the shape, proportions or other settings for your own scenario.

From the prototype root, using the [installed main interpreter](<installation.md>):

```powershell
.\.venv\Scripts\python.exe runners/run_Prepare.py --config configs/parametric_shapes_example.json --output outputs/my_shape_prepared
.\.venv\Scripts\python.exe runners/run_Energy_carriers.py --config outputs/my_shape_prepared/project.json --energy-config outputs/my_shape_prepared/energy.json --engine Monthly_SS --output outputs/my_shape_energy
```

Use fresh output names. Inspect `preflight.json`, `geometry.geojson`,
`sources/source_geometry.geojson`, `preparation.json`, `project.json` and
`energy.json` before interpreting `energy_annual.csv` and `energy_monthly.csv`.
Prepared source coordinates expose the actual dimensions. To emit tables instead,
set `geometry_format=tabular` in your setup copy. The generated tables retain
the individual wall areas/orientations, including courtyard facades, rather
than substituting a rectangle with the same area.

Choose any supported forward family using [solver selection](<solver_selection.md>).
Shape preparation does not modify its equations, fitting methods or system
assumptions. Once prepared, use the resulting project and energy inputs in the
existing runners; you do not need to recreate geometry manually for each method.

## Sequential shape runs

Study rows accept `shape`, `wing_width_fraction` and `wing_depth_fraction` along
with the existing area, aspect ratio, floors, height, orientation and zone count.
Blank cells inherit the setup; nonblank cells override it. For the walkthrough's
`house` profile, a separate run CSV can contain:

```csv
run_id,profile_id,shape,wing_width_fraction,wing_depth_fraction,zone_count,input_mode,compare_to
u_geo,house,U,0.2,0.3,3,geojson,
u_tab,house,U,0.2,0.3,3,tabular,u_geo
h_case,house,H,0.2,0.3,3,tabular,
```

The first pair requests same-method input-route equality. The H case has a
different envelope perimeter/orientation distribution; it requests no equality
with the U case. Different shape results need not be equal. Changing just
`shape` retains other inherited dimensions/proportions; use explicit columns
when that is not the intended experiment. Switching a setup with explicit wing
parameters back to a rectangle requires a separate rectangle setup/profile,
because blank cells inherit rather than delete those parameters.

The supplied [study JSON](<../configs/study_shapes.json>) and
[master CSV](<../configs/study_shapes.csv>) run 36 jobs in file order:
six shapes × 1/2/3 zones × GeoJSON/tabular. They declare 18 route-equality pairs.
They use Monthly_SS plus shared energy so each job has one method. Use a
separate study/profile to compare methods or introduce weather/system changes.

```powershell
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_shapes.json --output outputs/my_shapes --prepare-only
.\.venv\Scripts\python.exe runners/run_Study.py --config configs/study_shapes.json --output outputs/my_shapes --resume
```

`run_log.csv` includes the authored values and `effective_shape`; `source`
means an existing geometry dataset rather than a generated shape. Resolved
recipes and input snapshots retain all effective shape parameters. Consolidated
`annual.csv`/`monthly.csv` identify each `study_run_id`. Follow the active result
path in the log for zone/service detail and the per-job comparison report.
The [current validation status](<validation_status.md>) links completed numerical
examples and their evidence.

## Zoning, shading and current limits

Shape and zoning are independent. The complete plate is grouped as one zone,
ground/upper, or ground/middle/top. A six-storey three-zone H building still
has groups of 1/4/1 floors. Its wings are not separate thermal zones. Existing
interface storage mass and uncoupled-zone assumptions apply. See
[zone representation](<zone_representation.md>).

For a zoning-only experiment, use consistent operation across groups: the
supplied example is services on the ground floor and residential above, while
its one-zone variant uses the main residential schedule. This operation change
must not be attributed solely to zone count.

Detailed self/neighbour shading requires GeoJSON and explicit
`shading.mode=detailed` in the base project. Merely choosing U or courtyard does
not enable shading; the supplied shape example uses the existing default off
mode. Tables support off/supplied factors. Shading checks cover courtyard wall
direction, roof-hole exclusion and a low/high sun obstruction case; they are
not independent empirical validation of an urban solar model. Existing diffuse
and reflection limits remain. See [shading](<shading.md>).

General GeoJSON supports broader footprint geometry under the same extrusion
assumptions. The catalogue does not introduce setbacks, varying floor plates,
sloped roofs, horizontal perimeter/core zoning or interzone exchange. The
sensible shape comparisons do not independently qualify three-zone moisture.
Background construction, schedule, system and asset inputs still need review.

## Verification scope

`tests/test_parametric_shapes.py` covers independent area/perimeter formulas,
all shape/zone combinations at two rotations, nondefault proportions and plan
containment, courtyard boundaries/sampling/shading, invalid inputs, sequential
override/log/fingerprint behaviour and failure isolation. Numerical tests check
three-zone GeoJSON/tabular parity for each new shape with Dynamic_RC 5R1C/7R2C,
Monthly_SS, simplified and VBDD, including carrier conversion and zone allocation.
The 36-job executable plan adds Monthly_SS route checks for every zone count.

Use [sequential validation](<sequential_validation.md>) for test commands and
[validation status](<validation_status.md>) for the actual recorded outcomes.
The completed [footprint report and numerical index — optional archive](validation_archive.md)
retains annual/monthly CSVs and links each job's detailed results.
Code changes invalidate old study fingerprints as designed: use fresh studies
or expect verified resume to create new attempts. Preserve older results as
evidence of their original source state.
