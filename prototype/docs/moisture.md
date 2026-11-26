# Optional moisture and latent-energy component

## Scope and standards

As checked on 2026-11-05, [ISO 52016-1:2017](https://www.iso.org/standard/65696.html)
is published/current, confirmed in 2022. Its scope includes monthly and hourly
latent energy needs and hourly moisture loads. [ISO 52017-1:2017](https://www.iso.org/standard/65698.html)
provides generic transient zone heat/moisture balance assumptions. ISO 13790,
the lineage of the existing sensible monthly solver, is withdrawn.
[EN 16798-5-1:2017](https://www.evs.ee/en/evs-en-16798-5-1-2017) covers ventilation/AHU
energy including humidification/dehumidification. Its scope distinguishes the
monthly/seasonal Method 2, EN 16798-5-2, which excludes these humidity processes.

This addition is an explicit engineering mass-balance approximation. It is NOT
an implementation or certification of every normative procedure, default or
national choice in ISO 52016-1. The current ISO scope allows latent needs; it
does not make any chosen monthly-mean humidity formula automatically compliant.
For regulatory use the full applicable standard/national annex and system
method must be checked. The implementation separates useful needs, AHU process
loads and delivered equipment energy, rather than applying a generic latent
percentage to all cooling demand.

## State variables, units and reduced enthalpy convention

x is humidity ratio, kg water per kg dry air. It is not volumetric absolute
humidity in kg/m³, or water mass per kg moist air. Some legacy fields are named
specific_humidity; they contain this humidity ratio. RH is dimensionless 0–1;
pressure p is Pa; airflows g are kg nominal dry air/s. Existing m³/s or ACH
inputs use the shared nominal density rho=1.2 kg/m³:

    g = rho * V * ACH / 3600

Humidity limits follow temperature and pressure:

    x(T,RH,p) = 0.622 * RH * p_sat(T) / (p - RH*p_sat(T))

The reduced psychrometric enthalpy is h=cp_da*T+h_fg*x, with cp_da=1006 J/(kg K)
and h_fg=2,501,000 J/kg. Zone and AHU conversion use the SAME h_fg. Previously
the zone used h_fg+cp_v*T while the AHU and internal-vapour conversion used
h_fg. The new convention neglects vapour sensible heat, liquid-drain enthalpy,
water-feed heating and nonideal steam injection. Residual closure establishes
consistency within this approximation, not exact real-fluid enthalpy accuracy.

## Dynamic zone water balance

The implicit end-of-step equation is:

    rho*V*(x_next-x_previous)/dt
      = g_inf*(x_out-x_next) + g_vent*(x_supply-x_next)
        + G_internal + G_humidifier - G_dehumidifier

Internal water generation is G_internal=people_latent_W/h_fg. Ventilation uses
the full mechanical supply flow and its ACTUAL AHU supply humidity. Infiltration
sees outdoor air. Recirculation is resolved inside the AHU; multiplying the
supply flow by the outdoor fraction again would count its effect twice.
Humidity generation is independent of sensible gains; gains already expanded
from occupancy schedules must not be multiplied by occupancy a second time.

Free humidity is solved first. Available control adds/removes the water needed
to hold the low/high RH band at the calculated zone air temperature. Positive
latent_load denotes humidification; negative denotes dehumidification.
Humidity operation is independently scheduled. The existing dynamic solver
includes only air moisture storage, not hygroscopic materials or surface
condensation. RH above one is now exposed and flagged rather than hidden by a
display cap. Such intervals are outside the supported physical benchmark.

The plant now receives positive ZONE humidification as well as AHU
humidification; the former was previously omitted. Heating and cooling are
bucketed by sign per zone before summation, avoiding cancellation across zones.

## AHU water/energy accounting

For total supply g, outdoor fraction r and latent recovery eta_L:

    x_recovered = x_out + eta_L*(x_return-x_out)
    x_mix = r*x_recovered + (1-r)*x_return

Sensible recovery is applied separately on the same outdoor stream. Latent
recovery must not be inferred from sensible heat recovery; a plate exchanger
with no moisture transfer has eta_L=0. Fan energy follows total supply flow,
not outdoor flow alone. Return state is the previous dynamic timestep's state;
this explicit coupling is an additional temporal approximation.

If mixing is supersaturated, the previous code silently clipped x. It now
solves an equilibrium saturated state conserving reduced enthalpy and records
the mixing condensate. This releases condensation heat into the gas mixture;
it does not invent an external cooling load for adiabatic mixing.

For active cooling/dehumidification the coil cools towards the target dew point,
then reheats to the supply setpoint. At zero coil bypass factor:

    Q_coil,sensible = g*cp_da*(T_coil-T_mix)          [negative cooling W]
    Q_coil,latent   = g*h_fg*(x_supply-x_mix)         [negative extraction W]
    Q_reheat       = g*cp_da*(T_supply-T_coil)       [positive W]

The cooling_coil_load output is SENSIBLE coil cooling, including cooling to the
dew point. Its latent part is separate; add it once. Net sensible coil load
alone hides simultaneous cooling and reheat, so the complete energy route uses
gross heating/cooling coil outputs. Humidification is an ideal isothermal/steam
equivalent, not an adiabatic evaporative humidifier. Subzero active
dehumidifying coils are rejected: frost/defrost and fusion heat are not modelled.

Direct AHU diagnostics expose water and energy residuals. Passive condensation
can occur when the cooling supply is below the incoming dew point even with
active humidity control disabled. A dehumidification switch disables active
humidity demand; it cannot physically prevent condensation on an operating wet
coil. To omit the entire latent-energy component, use enabled=false. A real
dry-coil design would instead need different coil/supply conditions.

## Monthly additional component

The default method `profile` evaluates a quasi-steady water balance at the
weather/schedule input resolution. It does not execute an hourly RC or evolving
moisture-state solver. At each input interval it evaluates:

    F(x) = g_inf*(x_out-x) + g_vent*(x_supply(x)-x) + G_internal
    G_HU = max(-F(x_low),0)      when humidification is available
    G_DH = max( F(x_high),0)     when dehumidification is available

The AHU is evaluated at the same return/reference humidity as the zone water
balance. If neither humidity limit requires control, a free steady equilibrium
is solved. Without air exchange, active dehumidification can remove internal
vapour; otherwise positive internal generation has no steady equilibrium and
is rejected. Operation fractions multiply the
active device requirement once. Already scheduled airflows are not scaled a
second time. Binary schedules have the clearest interpretation; fractional
duty is an equivalent controlled portion of an interval, not a resolved cycle.

The monthly energy in each direction is:

    Q_HU,m = h_fg * sum(G_HU,i * dt_i) / 3.6e6
    Q_DH,m = h_fg * sum(G_DH,i * dt_i) / 3.6e6

Zone and AHU needs are retained separately. The AHU calculation also exports
the difference between gross sensible coil loads and the existing net-sensible
AHU convention. This adjusts reheat/cooling once without duplicating ventilation
in the zone sensible balance. Moisture is never multiplied by a sensible gain
utilisation factor. Existing sensible columns keep their meanings; additional
total_heating_with_moisture_kWh and total_cooling_with_moisture_kWh columns are
explicitly named in the direct monthly and VBDD outputs.

The alternative `monthly_mean` groups operating/nonoperating inputs and thermal
season states, uses operation-weighted weather/reference conditions, then applies
the same threshold balance. It reduces computation but loses within-month
threshold crossings and correlations. It is not equivalent to averaging the
positive demands. Even nearly constant daily humidity can vary enough between
days to cause major monthly cancellation. This method is optional, not the
recommended accuracy baseline.

Monthly indoor RH thresholds depend on reference setpoint temperatures,
whereas the dynamic model uses calculated air temperatures. Free-floating and
setback periods, moisture storage and restart loads therefore cause genuine
differences. No monthly utilisation parameter has been fitted to conceal these.
A future lean improvement is a daily/bin method or a one-state moisture-storage
integration driven by independently estimated indoor temperatures. Using a
dynamic prediction as the candidate's normal input would invalidate an
independent comparison; it is permissible only as a labelled diagnostic.
Dynamic window-opening airflow is not inferred by this component: monthly
moisture calculation rejects implicit natural-ventilation control and requires
an explicit equivalent airflow schedule for that case.

The prepared monthly component is shared by Monthly_SS, simplified mappings,
VBDD and energy adapters. An in-memory cache, bounded to 64 entries per weather
object, hashes all relevant geometry, airflow, moisture, RH, temperature, weather
and operating inputs. It is invalidated by scenario mutations; no demand
prediction is cached into a physical input.

## Configuration and schedules

Add this optional object under `operating` in the shared project JSON:

```json
"moisture": {
  "enabled": true,
  "humidification": true,
  "dehumidification": true,
  "method": "profile",
  "seasonal": true
}
```

With seasonal=true, active humidification follows heating-season availability
and active dehumidification cooling-season availability. Set seasonal=false for
year-round humidity control independent of sensible seasons. Each direction can
be disabled separately. Shared complete energy runs enable the dynamic latent
balance consistently with this object. Full moisture comparison requires
ahu_mode=extended; basic retains the historical compatibility algorithm and is
not used as the corrected physical reference.

Schedules accept `humidity_operation`: a scalar or the usual 24-hour
weekday/weekend or weekday/Saturday/Sunday profiles, in [0,1]. Default is one.
This schedules humidity equipment; ventilation and infiltration continue using
their existing independent flow schedules. Example operating schedules are in
data/examples/schedules_moisture.json; their office hours are illustrative.

Raw standalone Monthly_SS_simplified CSVs can set latent_enabled=1 and provide monthly
humidity_ratio_kg_kg, humidity_operation_fraction, RH limits and optional internal
vapour generation. Its calculation uses the same m³/h flow inputs, with explicit
AHU outdoor fraction/latent recovery/supply parameters when supplied. It is a
monthly-mean approximation. Alternatively import the prepared four moisture/
coil-adjustment columns into timeseries.csv; these REPLACE the calculation.
The legacy standalone converter attaches them to heating/cooling; dedicated
devices are supported by the shared energy layer.

## Equipment association and delivered energy

Each energy building accepting latent inputs must explicitly supply:

```json
"moisture_services": {
  "humidification": "heating",
  "dehumidification": "external_dehumidifier"
}
```

`heating`/`cooling` reuse the selected zone heating/cooling technology; otherwise
the value is an explicit technology ID. Each remains a separate service in the
energy report, so sharing a generator never means summing a latent term twice.
Performance curves, efficiencies, auxiliaries, carriers and meter balances use
the existing common converter. For a useful latent demand Q and technology
performance p, E_delivered=Q/(eta_chain*p). A dehumidifier latent COP is useful
latent energy per electricity, not a sensible cooling EER or litres/kWh.
Conversion from a manufacturer's water-removal efficiency must use h_fg and
matching test conditions. Example performance numbers are illustrative.

Per the user's equipment choice, dedicated electrical equipment rejects heat
outside the conditioned zone. A portable room dehumidifier would return latent
condensation heat plus electricity as room sensible heat; that coupled feedback
is not represented by this route. Isothermal/steam humidification is supported;
adiabatic humidifier cooling, desiccant regeneration, frost, condensate recovery,
device capacity cycling and detailed boiler steam generation remain extensions.

## VBDD and inverse regressions

VBDD keeps the sensible degree-day formulation and adds the prepared physical
latent needs. They do not enter its temperature-linear solar fit or sensible
utilisation factors. Collapsed sensible alternatives retain a sum of physical
zone moisture components; mixing different RH bands into a fictional single
zone would change the moisture-control problem.

The 5P inverse backend optionally supports an EXTENDED humidity signature:

    E_m/days = b0 + bH*max(TH-T_m,0) + bC*max(T_m-TC,0)
               + bHU*u_m*max(x_low-x_m,0)
               + bDH*u_m*max(x_m-x_high,0)

Weather inputs accept humidity_ratio_kg_kg and optional humidity_operation.
Monthly humidity is operation-weighted; u_m is the mean operating fraction.
Thresholds and either humidity direction are explicit controls. Configuration:

```json
{"backend":"5p_monthly", "options":{"humidity":{
  "enabled":true,"humidification":true,"dehumidification":true,
  "low_ratio":0.006,"high_ratio":0.012}}}
```

Its model ID is 5p_monthly_humidity. It is no longer a five-parameter signature.
Temperature breakpoints and all coefficients are fitted jointly using training
data only; prediction reuses the frozen thresholds/coefficients. At least twelve
training months are required and rank-deficient designs are rejected. Twelve
months alone are not strong validation; use more years and held-out months.
Temperature and humidity correlation can make coefficients poorly identifiable.
Design conditioning is reported. Coefficients are not direct estimates of ACH,
thermal properties or COP. They describe the selected meter boundary; do not add
predicted latent energy again to a meter model already fitted to total energy.
OpenDSM backends are unchanged and do not silently accept these extra inputs.

## Verification and use

Run from the prototype root with dependencies installed:

```powershell
$env:PYTHONPATH='src'
python -m pytest -q
python scripts/verify_moisture.py --output outputs/my_moisture_verification
python -m dt_prototype.Energy_carriers.cli --config configs/example_moisture.json --energy-config configs/energy_moisture_example.json --engine all --output outputs/my_complete_energy
```

The new validation set covers eight controlled scenarios and the five original
EPW buildings, both dynamic models and the three monthly families, including
the monthly-mean alternative. Water and reduced-enthalpy closure are independent
unit checks. Steady continuous cases are compared to analytic mass balances;
intermittent, alternating-humidity and real-weather cases report discrepancies
without tuning to agreement. See reports/moisture_20261105/implementation_report.md.

The tests also exposed/fixed zero-gain cooling utilisation and the inward
heat-transfer limit for enhanced monthly cooling. Negative heat transfer is
inward sensible gain, not a tiny positive loss. The protected original standalone
reference route preserves its byte-for-byte numerical output. Existing shaded
workbooks are frozen sensible verification artifacts; they do not claim to
verify the newly added latent component or new extreme-climate limits.
