# Surface shading and seasonal glazing

## Calculation contract

The shared preprocessing stage supports `off` (default), `supplied` and
`detailed`. Modes are mutually exclusive. GeoJSON accepts all three; tabular
geometry accepts off and supplied. Shading is calculated before zone assembly,
so Dynamic_RC 5R1C/7R2C, Monthly_SS, Monthly_SS_simplified mappings,
Monthly_SS_VBDD and shared PV/solar-thermal production use the same corrected
irradiance. Monthly sensible humidity limitations are unchanged.

The retained fraction f is in [0,1], with 1 meaning no obstruction. At each
timestep, B is unshaded plane-of-array direct irradiance and G is global
irradiance, both W/m². Corrected values are B'=f B and G'=G-B+B'. Diffuse and
ground-reflected radiation remain unchanged. No multiplier is applied to the
complete global irradiance. The imported EUReCA `thermal_zone.py` 1C opaque
term was corrected from f*TRV to f*BRV+DRV, matching its 2C convention. This
does not change the unshaded reference configuration (f=1).

## Project configuration and building roles

Add an optional top-level project configuration object:

```json
"shading": {
  "mode": "detailed",
  "sample_spacing_m": 5.0,
  "max_samples_axis": 6,
  "roles": {"1": "simulate", "18": "obstacle", "19": "ignore"}
}
```

The roles map overrides a GeoJSON feature's `simulation_role` property.
Unspecified roles default to `simulate`. Simulate buildings receive thermal
calculations and cast shadows; obstacle buildings cast shadows but do not
require envelope/end-use/system references; ignored buildings do neither.
Roles remain effective in off mode, when no geometric shading is calculated.
Every feature still needs a valid supported polygon and physical height.

IDs and names must be unique. Surface identity uses the building ID, zone
label and surface index. GeoJSON also records a `surface_id` string such as
`upper:3`. Changing ring order or zone topology can change these indices;
regenerate supplied factors after such geometry changes. Tabular exports retain
surface_id, but intentionally omit coordinates. Detailed mode is rejected for
tabular projects even if their geometry was originally exported from GeoJSON.

## Detailed method and computational cost

Footprints are projected in metres and extruded from z=0 to Height. All outer
and courtyard ring edges become vertical rectangles. Zone splits retain their
physical elevations. Area corrections such as ExtWallCoeff do not distort
obstacle coordinates. Adiabatic walls remain physical obstacles; adiabatic roofs
retain irradiation for renewable generation. Obstacle surfaces are not
duplicated as whole-building plus zone alternatives.

Each wall uses a regular midpoint grid along its width and height. Each roof
uses an XY midpoint grid clipped to the polygon, excluding holes. Uniform cells
have equal area weight. Requested spacing sets the number of points, bounded
per axis by max_samples_axis; narrow concave roofs refine if no sample lands
inside. A wall's factors are area fractions, assuming uniform glazing/opaque
distribution on that surface. Explicit window location is not modelled.

For each above-horizon, sun-facing irradiance timestep, rays from those points
towards the sun are intersected analytically with every obstacle rectangle.
The XY segment intersection gives travel distance; the ray's elevation then
gives intersection height. A positive-distance hit within the rectangle blocks
the ray. The fraction of unobstructed points gives f. The receiving plane's
zero-distance hit is discarded; other surfaces of the same building remain
eligible, including perpendicular wings. Overlapping shadows combine by logical
union, so multiple obstacles do not multiply losses.

This implementation adds no runtime dependency beyond NumPy/pandas. It works
in sample-by-time arrays, not a surfaces-by-surfaces-by-time tensor, and reuses
the resulting surface series in all solvers. Work scales approximately with
receiver samples × obstacle walls × illuminated timesteps. The present version
does not use a spatial index or truncate distant obstacles. Very large city
scenes should be benchmarked before use; the cap controls spatial sampling,
not the number of buildings. It is unnecessary to simulate neighbours merely
to include their geometry.

Default 5 m spacing / six samples per axis is a screening starting point, not
an accuracy guarantee. Compare against 2.5 m / twelve samples per axis and
inspect irradiation and demand differences. Increase resolution near narrow
recesses or small important windows. There is no empirical measured-building
validation implied by convergence or model agreement.

## Supplied factors for either input route

Use `"shading":{"mode":"supplied","factors_file":"factors.csv"}`;
the path is relative to the project configuration and participates in its input
hashes. CSV format:

```csv
building_id,zone_id,surface_index,month,beam_factor
1,upper,0,1,0.65
1,upper,0,2,0.70
```

The example is abbreviated: every listed surface must have exactly twelve
unique rows (months 1–12). Duplicate keys, invalid factors, missing months and
unknown receiver surfaces are rejected. Unlisted surfaces are unshaded. These
are direct-beam factors, not global-radiation or blind factors. Surface index
matches surfaces.csv or serialized GeoJSON-derived geometry. Monthly factors
are expanded to timesteps; they preserve appropriate monthly energy under the
source weather but cannot reproduce moving shadows or exact dynamic demand.
Detailed and supplied factors cannot be stacked.

## Seasonal window coefficients and double counting

Envelope window inputs accept:

```json
"shading_coef": 1.0,
"shading_coef_winter": 0.9,
"shading_coef_summer": 0.4,
"summer_months": [5, 6, 7, 8, 9]
```

Summer months are an explicit unique list of integer months. Every other month
is winter, so shoulder months are unambiguous. Each seasonal coefficient
REPLACES the annual coefficient. Omitted seasonal values fall back to the annual
value; zero is a valid override. This works in GeoJSON and tabular off mode too.
Calendar and coefficients are envelope parameters for future scenario sampling.

These glazing coefficients multiply both direct and diffuse window gains and
describe blinds/shutters/local devices. Geometric/supplied beam factors affect
the surface's direct irradiance, including opaque absorption. They may coexist
only when they represent distinct effects. Do not include the same neighbouring
building or courtyard obstruction in both coefficients. Keep shading_coef=1
when supplied factors already represent all window shading, unless a separate
device reduction is intended. Never interpret an adiabatic boundary as shading.

## Monthly export and simplified/VBDD boundary

Every runner exports shading.json (method, controls, roles, sampling count,
elapsed time, geometry/time hashes) and shading_monthly.csv (per surface/month
unshaded and shaded direct/global irradiation in kWh/m², retained energy ratios,
area, orientation and window gains). Factors are ratios of energy sums:
F_B=sum(f B dt)/sum(B dt), not averages of clock-hour visibility. Undefined
zero-energy ratios are blank. Reimport may replace those with 1, which has no
energy effect for that source month/weather.

shading_window_monthly.csv sums glazing solar gain kWh by zone and by building
(`__building__`), including frame, SHGC, seasonal coefficients and the existing
0.9 diffuse-glazing correction. Join building/period keys to standalone Monthly_SS_simplified
timeseries and provide `window_solar_gain_kWh`. That optional value REPLACES its
aperture calculation; do not apply another shading factor. The existing
solar_gain_multiplier remains an explicit scenario multiplier. The standalone
building table also accepts shading_factor_winter, shading_factor_summer and a
comma-separated summer_months calendar; an optional timeseries shading_factor
overrides these. These last factors act on complete window gains, not beams.

For VBDD the physically preferred default is `--solar direct`: use the same
post-shading monthly net solar gains as Monthly_SS. No temperature fit is needed
to obtain a simple monthly model. The optional temperature-linear method is
retained and refitted after geometry, seasonal shading or weather changes. Its
RMSE, R² and temperature domain diagnose the approximation. It fits net gains,
including the reference long-wave term, which may be negative. Standalone
Monthly_SS_simplified's window-only term must not receive these net-gain coefficients.
Possible future alternatives are separate seasonal fits or a fit to positive
short-wave gains with long-wave exchange retained explicitly. They require
named variants and independent verification; they are not silently substituted.

## Tilted roofs and collectors: extension note

The low-level tilted_irradiance formula can calculate generic surface tilt and
azimuth. The existing lookup still bins vertical azimuths and maps tilts below
45° to horizontal, others to vertical. A generic orientation extension must
replace this lookup with actual plane orientation and use appropriate sky-view
factors in thermal calculations. The current GeoJSON route creates flat roofs
and vertical walls only. Detailed shading therefore supports horizontal rooftop
receivers, including shadows from taller buildings, but does not create pitched
roofs, parapets or independently tilted PV/solar-thermal planes. Those require
additional geometry inputs. Collector irradiance currently follows its roof.
Future planes should share the same irradiance/shading infrastructure, while
collector-row geometry and electrical mismatch remain separate extensions.

## Verification and refresh

Run `python -m pytest tests` and `python scripts/verify_shading.py`. The latter
regenerates all five study buildings through both input formats, both dynamic
networks, Monthly_SS, simplified zone-sum/collapsed and VBDD direct/linear/fixed
variants. It compares off and supplied routes, reports detailed-shading energy
effects without imposing a heating/cooling direction, and performs a sampling
refinement pass. Outputs are versioned and never overwrite prior evidence.
Geometry visibility is also checked against analytic ray/height cases, partial
shadows, perpendicular wings, concave roofs, courtyard holes and self-hit limits.

Verification workbooks consume prepared solar/renewable quantities; Excel does
not trace rays. Changing geometry, weather, sampling or seasonal coefficients
requires regenerating those quantities and their frozen Python reference values.
Workbook formulas remain independently recalculable monthly thermal and energy
balances. Dynamic-hourly and supplied-monthly runs are different approximations.
