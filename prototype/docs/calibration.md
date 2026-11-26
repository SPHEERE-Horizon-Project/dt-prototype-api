# Calibration of forward-model parameters

`dt-calibrate` adjusts a few global input parameters of an existing setup so that the
monthly simulated energy on one meter boundary matches a measured series on the training
months, freezes the best parameter set as a new input snapshot and scores it on months it
never saw. It calls the existing preparation, forward and alignment code; it adds no
physics. Added on 15 November 2026 (WP12).

```bash
dt-calibrate --config calibration.json --output outputs/calibration_2023
```

(`runners/run_Calibrate.py` without installation; `calibrate` stage type in
[recipes](recipes.md).) Template: `configs/calibration_template.json`.

## Configuration (schema 1.0)

| Field | Meaning |
|---|---|
| `setup` | A `dt-prepare` setup (`project_config`, `energy_config`, optionally a parametric `building`). Its files are never changed |
| `engine`, `model`, `diagnostics`, `representation` | The forward run of every candidate and the result rows compared (one engine; `model` only for Dynamic_RC; `diagnostics` defaults to `core`) |
| `measured` | `observations`, `clock` and exactly one series, in the format of `dt-align` (same carrier and meter boundary rules; useful demand against a meter is refused) |
| `parameters` | List of `name, low, high, start` (and `feature` for the signature method). Names are study overrides: `infiltration_ach`, `wwr`, `heating_setpoint_C`, `cooling_setpoint_C`, `pv_roof_fraction`, `solar_thermal_roof_fraction`, the scale overrides (below) and, for parametric setups, the dimensions. The bridge method accepts the parameters of its groups (see [bridge method](#bridge-method)) |
| `method` | `signature`, `sampled` or `bridge` |
| `objective` | `cvrmse_monthly` (signature, sampled): CV(RMSE) of Guideline 14-2023 Eq. 4-4 with p = 1 over the training months; `bridge_least_squares` (bridge) |
| `budget` | Number of forward runs of the search (at least 2); for `bridge`, the forward runs (at least 3 per period + 1) |
| `holdout_months` | Months (`YYYY-MM`) kept out of the search; the other aligned months are the training months (at least 6 for `signature`, 2 for `sampled`; for `bridge` the months lie in the `periods` and at least P + 3 rows must remain) |
| `periods`, `bridge` | Bridge method only (below) |
| `tolerance_pct` | Candidates within this many percentage points of the best objective are flagged, to show that several parameter sets fit equally well |
| `acceptance` | `maximum_abs_NMBE_pct`, `maximum_CV_RMSE_pct`, `minimum_holdout_months`; no defaults. Guideline 14-2023 gives 5 % and 15 % for monthly calibration data |
| `seed` | Required for `sampled`, refused for `signature` |

Set points are scalar overrides: they replace the whole set-point profile, as in studies.

**Scale overrides** (added 18 November 2026, WP-C2; `common/input_scaling.py`). They act on
the library entries the setup uses, and s = 1 leaves the snapshot byte-identical:

| Override | Effect (tested exactly) | Typical signature feature |
|---|---|---|
| `opaque_u_scale` (0 < s ≤ 10) | Air-to-air U × s of external walls, roofs and ground floors (GroundFloor factor 0.7 included). Layered constructions: every conductivity × R_net / R_net,new, so that U is exact; thickness, density and specific heat kept. `u_value` form: U × s. Refused above the film limit, with the limit in the message | `heating_slope` |
| `window_u_scale` | Window U × s; SHGC, frame and shading unchanged | `heating_slope` |
| `electric_gains_scale` | Appliance and lighting profiles × s (radiant fractions unchanged): appliances energy and their gains × s | `base_load` (electricity), `heating_change_point` (gas) |
| `dhw_scale` | DHW draw-off profile × s: DHW energy × s | `base_load` (gas or DHW meter) |
| `heating_generation_scale` | Every performance coefficient of the `zone_heating` and `ahu_heating` technologies × s: heating delivered ÷ s for the same useful heat. Refused when such a technology also serves another service or a moisture route | `heating_slope` |
| `ventilation_flow_scale` | Mechanical ventilation profile × s: AHU coil energy × s for unchanged temperatures | `heating_slope` (and AHU reheat outside the season) |
| `ahu_heat_recovery_eff` (absolute, 0–0.95) | Sensible heat recovery of the AHU blocks | — |

Two consequences:
- **On a single heating meter, `heating_generation_scale`, `opaque_u_scale`,
  `window_u_scale` and `infiltration_ach` are interchangeable:** only H/η is identifiable
  from the slope. Calibrate one of them and fix the others from evidence, or use the bridge
  method's groups.
- **Thermal behaviour of scaled layers.** Because a layered construction is scaled through
  its conductivities, the room-face capacity of ISO 13786 (κ) and the 7R2C R1/C1 follow the
  new conductivities, as they would physically. The areal heat capacity is unchanged.
The weather of the setup should be the measured year (see
[measured weather](measured_weather.md)); the measured year must be the simulated one.

## Methods

**`signature`.** At most three parameters, each steering one feature of the 5p_monthly
energy signature: `base_load`, `heating_slope`, `heating_change_point`, `cooling_slope`,
`cooling_change_point`. The signature is fitted to the measured and to the simulated
training months with the same monthly mean outdoor temperatures (from the run's weather
file). Each step multiplies a parameter by (feature measured ÷ feature simulated)^(1/e),
where e = d ln(feature) ÷ d ln(parameter) is estimated from the last two runs (1 at the
first step, or when the estimate is outside 0.05 to 20). A step changes a parameter by at
most a factor 2 and stays within [low, high]; parameters must therefore be positive. The
search stops when every feature is within 0.5 % of the measured one, when no parameter
moves, or when the budget is used. The change points come from a 0.1 °C grid, so a
change-point feature moves in steps of 0.1 °C. (Until 15 November 2026 the grid was the
0.5 °C default of the inverse model; with the corrected 5R1C capacity, set points 21.0 and
21.5 °C then gave the same change point and the search stopped on a compensating pair,
infiltration −8 % and set point +0.5 °C. Evidence: `reports/wp17b_5r1c_capacity_20261115/`.)

**`sampled`.** The start point and `budget − 1` uniform draws within the bounds, made by
the existing sampler (`scripts/sample_study.py`, seeded) and run by the existing study
runner. Every candidate is ranked on the training months.

## Outputs

| File | Content |
|---|---|
| `candidates.csv` | Every forward run: parameter values, training months, training CV(RMSE) and NMBE, rank, `within_tolerance`; for `signature` the simulated features and the fit status |
| `frozen/` | `dt-prepare` snapshot with the best parameters (`project.json`, `energy.json`, `pipeline.json`, `preparation.json` with the overrides) |
| `frozen_run/` | Forward run of the snapshot; the calibration stops if it does not reproduce the best candidate's run |
| `holdout.json` | Training and holdout scores of the frozen run and the acceptance outcome with its reasons |
| `manifest.json` | Configuration and input hashes, method details (stop reason, measured signature, sampler record), best candidate, candidates within tolerance; `status` is `failed` with the error if a run breaks |
| `calibration_card.json`, `calibration_card.md` | Bridge method only: the calibration card (below) |

The holdout months are used only after the best candidate has been chosen; changing the
measured holdout values leaves `candidates.csv` unchanged (tested). Calibration does not
identify unique physical parameters: a lower infiltration with a higher set point can fit
almost as well, which is why the candidates within tolerance are listed.

## Bridge method

Added on 18 November 2026 (sessions B1 + B2 of the bridge plan). The parameters are
estimated **through the tool's own monthly balance**, not by searching forward runs. The
derivation, the literature and the synthetic experiments are in the analysis
`regression_bridge_calibration_20261118.md` and its AHU addendum
`ahu_inverse_modelling_20261118.md` (session folder, outside the repository).

### Equations

For a parameter vector θ and a measured month *m* of a period (one calendar year with its
own weather), the metered building is prepared with that period's weather, and the monthly
rows of `Monthly_SS_VBDD.preprocessing.prepare_building` (individual zones) are solved by
`Monthly_SS_VBDD.model.simulate`, both unchanged. The four balance paths are summed over
the zones:

```
Q_zone_heating,m(θ), Q_ahu_heating,m(θ), Q_zone_cooling,m(θ), Q_ahu_cooling,m(θ)
```

Zone heating is `24d/1000 · max(0, H_h(θ_h − θ̄e) + o_h − η_h G)`, the variable-base
degree-day form of [the VBDD guide](vbdd_three_collapsed_approaches.md). The AHU coil comes
from `_ahu_sensible_balance`, the same function as Monthly_SS. These paths equal the
Monthly_SS forward results to rounding; this is checked in every run, and the run stops
above 1e-6. Each metered series is attributed exactly to the paths:

```
E_s,m = Σ_p a_s,p,m · Q_p,m(θ) + b_s,m
```

- **Coefficients.** a follows the Energy_carriers equations at monthly resolution:
  delivered ÷ useful = 1/(chain × performance at the month's outdoor temperature), plus
  the auxiliary rate on electricity. It is read from one Monthly_SS run as per-service
  ratios.
- **Remainder.** b is the rest: DHW, appliances, fans, base load and solar-thermal netting.
- **Verification.** A second run with the calibrated parameters perturbed (+0.1 ach,
  +1 K) must be reproduced to 1e-6. Otherwise the series is refused, for example grid
  import netted against PV, whose netting is not linear (use
  `electricity_gross_consumption`).
- **Separate paths.** Zone and AHU heating usually have different coefficients: in the
  five-building example the AHU technologies have regulation efficiency 1.0 and the zone
  emitters 0.82–0.88.

The estimate minimises the (weighted) squared residuals of the used rows. The method is a
projected Levenberg–Marquardt within the bounds, with a forward-difference Jacobian of the
preparation (no engine run).

| Weighting | Weights | Covariance |
|---|---|---|
| `ols` (default) | One residual variance per series (feasible GLS; one series = ordinary least squares) | s² (JᵀJ)⁻¹ for one series, (JᵀWJ)⁻¹ otherwise |
| `wls_relative` | 1/(σ_rel · predicted)², with `relative_meter_sd` = σ_rel | (JᵀWJ)⁻¹, plus the χ² of the residuals |

- **Joint 95 % region:** (θ − θ̂)ᵀ C⁻¹ (θ − θ̂) ≤ P · F(0.95; P, dof), with dof = rows − P.
- **Marginal intervals:** t(0.975; dof).
- With few months the χ² quantile under-covers, so F is used (`mv_statistics.f_quantile`).

**Robust covariance (`bridge.covariance`, decision D1 of 19 November 2026).** OLS assumes one
variance per series. Meter errors are usually proportional to the consumption, and a meter's
months differ by a factor of 5–10, so the model covariance above can be too small. In the
five-building verification its joint coverage was 0.65 on one building at 3 % relative noise.

- `robust`: the HC3 sandwich A⁻¹ (Σᵢ (wᵢ eᵢ / (1 − hᵢᵢ))² JᵢᵀJᵢ) A⁻¹, with A = JᵀWJ and the
  leverages hᵢᵢ = wᵢ Jᵢ A⁻¹ Jᵢᵀ (1 − h is held at 0.05 or more). It needs no noise model.
- `model`: the covariance of the table above.
- `auto` (default): `robust` for `ols` without priors; `model` for `wls_relative` (the noise
  model is stated) and with priors (the posterior).

On a linear model with 10 % proportional noise, HC3 covers 0.96 and the model covariance 0.91;
with constant noise HC3 covers 0.93 (14 rows). Both covariances are in `estimate.json`
(`covariance_method`, `covariance_alternatives`). The chosen one feeds the intervals, Type B,
B4 and B6.

**Holdout against the prediction band (D2).** The Guideline 14 holdout limits stay in
`holdout.json` as before. With few holdout months and p = 1 they reject a correct model often:
26 % at 3 % noise with two months. `bridge/holdout_band.json` adds a test against the model's
own prediction band:

- prediction sd² = J Cov Jᵀ (parameters) + meter noise (the series' residual variance, or
  (σ_rel · predicted)²), at least 0.1 % of the prediction;
- z = (measured − predicted)/sd per holdout month, `within_95` at t(0.975; dof);
- **consistent** if Σ z² is below χ²(0.95; n); otherwise the warning
  `holdout_outside_prediction_band`. The card shows both outcomes.

### Rows

Every measured month of every series gets one reason in `bridge/rows.csv`:

| Reason | Meaning |
|---|---|
| `used` | Measured over the whole month, not a holdout month, and its predicted energy depends on θ |
| `holdout` | Listed in `holdout_months`; scored only after the estimate |
| `not_measured` | Missing or incomplete month |
| `partial_operation` | A heating or cooling path the series carries is available for only part of the month (for example a heating season starting on 15 October). Excluded for monthly engines (`partial_months: auto` or `exclude`); `keep` uses it. The residual is still reported; a miss above 3 s is a warning |
| `independent_of_parameters` | The prediction does not depend on θ (no path on the series, or a zero Jacobian row: for example AHU reheat in the cooling season, which uses the cooling set point) |

Months **without zone heating stay in the fit when they depend on θ**. AHU reheat outside
the heating season is the main source of information on the AHU flow: in winter the flow
acts like infiltration on the slope and like the set point on the level. For each parameter
the share of its *conditional* information that comes from those months is reported:

```
share_i = 1 − C_all,ii / C_without,ii
```

This is the fraction of its precision, given the other parameters, that would be lost
without those months. Above 50 % there is a warning: "the estimate rests on the AHU
behaviour outside the heating season". For the AHU flow of Test building 1 the share is
close to 1 (test).

**Excluded months must still fit (D3).** Months that do not depend on the calibrated parameters
(`independent_of_parameters`) carry no information on them, but they must still match the
meter. A wrong fixed input, for example the AHU flow, shows there first. In the verification it
missed the summer meter by 10–18 % on two buildings while the winter months fitted. Their
relative residuals are compared with the meter's relative noise σ: stated for `wls_relative`;
otherwise the used months' pooled residual variance over their mean squared prediction, at
least 2 %. A month beyond 5σ, or a mean beyond 5σ/√n, gives `excluded_month_misfit`.

On the five-building runs with correct inputs this flagged 1 of 225, a monthly-mean weather
year with a real summer misfit. The misfits of 10–14 % from a wrong AHU flow were all flagged.

### What can be identified

One heating meter carries about two numbers: the loss coefficient over the generation
efficiency (H/η), and the balance point (set point against the useful gains). Parameters
are grouped accordingly, and **without priors at most one parameter per group** is
accepted:

| Group | Parameters (one of them without priors; several when each has a prior) |
|---|---|
| H | `infiltration_ach`, `opaque_u_scale`, `window_u_scale` |
| balance | `heating_setpoint_C`, `electric_gains_scale` |
| ventilation (AHU) | `ventilation_flow_scale`, `ahu_heat_recovery_eff` |
| base | `dhw_scale`, through a DHW term (useful DHW × value ÷ start; coefficient from the DHW technology and the solar-thermal rule of Energy_carriers) |
| meter | `heating_generation_scale`, through the delivered part of the heating coefficients (× start ÷ value; auxiliaries unchanged). When it is calibrated, the Type B term of `meter_efficiency_relative_sd` is replaced (not added) |

When a parameter also moves the remainder b of a series, the verification run fails for
that series and the series is refused. Examples: electric gains on an electricity meter
(appliances), or ventilation flow on an electricity meter (fans).

Parameters that act on several groups at once (`wwr`, `cooling_setpoint_C`, dimensions) are
refused. Even when identifiable, infiltration and set point are strongly correlated
(−0.9 to −0.97 in the tests). Always read the joint region (`estimate.json`:
`joint_95.half_axes` and `directions`), not two separate intervals.

### Priors (B3)

A parameter may carry a Gaussian prior:

```json
{"name": "opaque_u_scale", "low": 0.5, "high": 2.0, "start": 0.8, "prior": {"mean": 0.8, "sd": 0.2}}
```

The prior must have sd > 0 and its mean inside the bounds, which also truncate it. **The tool
supplies no default prior.** State the source of each one (survey, design documents,
archetype range) in the configuration's `description`.

**Effect:**
- The estimate is the MAP: the priors are pseudo-observations of the parameters with
  weight 1/sd².
- The posterior covariance is (JᵀWJ + diag(1/sd²))⁻¹.
- With priors, several parameters of one group may be calibrated together. Each of them
  must have a prior.

**Outputs:**
- `estimate.json` → `priors.posterior` per parameter: prior mean and sd, posterior mean and
  sd, `shrinkage` = 1 − sd_post/sd_prior, `data_informed` (shrinkage ≥ 0.5), and how far the
  estimate moved from the prior in prior standard deviations.
- `estimate.json` → `priors.allocation`, for a group with several parameters:
  - the share of the change of the group's quantity carried by each parameter (H, the
    balance temperature or the annual AHU heating);
  - the linear-Gaussian closed form sd_i² (∂q/∂p_i)² / Σ_j sd_j² (∂q/∂p_j)², as a check.
  - The two agree exactly when the data fix only that quantity (tested on a collinear
    model). In the tool they differ somewhat, because the data carry a little
    information on the split as well. For infiltration against the opaque U scale this
    comes through the solar and long-wave terms of opaque surfaces.
- `estimate_data_only.json`: always written with priors. It is the estimate without priors,
  with the first parameter of each group calibrated and the others at their start values.
  The difference to `estimate.json` shows what the priors did.

**Reading shrinkage:**
- Near 1: the data decided the parameter.
- Near 0: the prior did, and the posterior is the prior.
- On a noise-free synthetic meter every shrinkage is close to 1. The residual-variance floor
  then makes the data extremely informative, so priors have no visible effect.

Guidance ranges, **as examples only** (they are not defaults):

| Parameter | Typical prior | Typical source |
|---|---|---|
| `infiltration_ach` | Archetype value ± 50 % | Construction period, blower-door test if any |
| `opaque_u_scale`, `window_u_scale` | 1.0 ± 0.2–0.3 | Archetype library against design documents, thermal bridges |
| `heating_setpoint_C` | Declared value ± 1–1.5 K | Occupant survey, BMS |
| `electric_gains_scale` | 1.0 ± 0.3 | Electricity meter, occupancy |
| `ventilation_flow_scale` | 1.0 ± 0.2 | Design or commissioning flow (AHU addendum: the recommended default without an AHU sub-meter) |
| `ahu_heat_recovery_eff` | Nameplate ± 0.05–0.1 | Data sheet, maintenance |
| `dhw_scale` | 1.0 ± 0.3 | Occupants, DHW meter |
| `heating_generation_scale` | 1.0 ± 0.05–0.1 | Boiler data sheet, flue-gas test |

### Dynamic engines: the consistency step (B4)

The bridge equations are the monthly balance, exact for Monthly_SS and Monthly_SS_VBDD. When the
calibrated engine is different (`Dynamic_RC` 5R1C or 7R2C, `Monthly_SS_simplified`), the bridge
estimator is used as an **auxiliary model**, as in indirect inference (Gouriéroux, Monfort and
Renault 1993):

1. θ̂₀ = g(E_measured), the bridge estimate from the meters.
2. At a trial θ_k, the engine runs on every measured period, and the same estimator is applied
   to its meters: θ̃(θ_k) = g(E_engine(θ_k)). It uses the same rows, the weights of the measured
   fit held fixed, and the same priors.
3. θ_{k+1} = θ_k + (θ̂₀ − θ̃(θ_k)), within the bounds. The step stops when every gap is below
   0.05 standard errors or 0.2 % of the bound range, whichever is smaller (against a model-form
   misfit the auxiliary standard errors are inflated), or at `bridge.consistency_iterations`
   (default 6) or the budget.
4. The binding matrix B = ∂θ̃/∂θ is estimated with one engine run per parameter and period, and
   Cov(θ̂) = B⁻¹ Cov(θ̂₀) B⁻ᵀ.
5. **At a bound (D4).** If the auxiliary estimate on the measured data, or the one on the final
   engine run, is at a bound, the zero gap there carries no information: both are clipped. The
   stop reason is then `at_bound`, never `converged` (`at_bound` lists the parameters).
   - `consistency_unreliable` is warned when the stop is `at_bound` or the binding matrix was
     not computed. The remedy is a prior or a wider bound. In the verification the AHU flow ran
     to its bound on two buildings without a prior and was recovered with one.
   - `consistency_not_converged` is warned when the step only ran out of iterations or budget
     while still moving (value: the last gap in auxiliary standard errors). Raise
     `bridge.consistency_iterations` or the budget.

Settings:
- `bridge.consistency` is `auto` (on for engines other than Monthly_SS and Monthly_SS_VBDD),
  `on` or `off`.
- With Monthly_SS and `on`, the binding is the identity and θ does not move (tested).

Outputs:
- `consistency.json`: auxiliary and structural estimates, the binding matrix, both
  covariances, the iterations.
- `consistency_iterations.csv`.
- With a binding matrix, the meter-efficiency Type B half-range is also mapped through it
  (`half_range_structural`).

**Reading B.** Near the identity, the bridge represents the engine well. Large off-diagonal
terms show where the engine's dynamics shift one parameter's effect onto another.

Test: noise-free 5R1C truth at 0.8 ach and 21.0 °C, calibrated with Dynamic_RC 5R1C.
- The bridge alone gives 0.59 ach and 22.8 °C.
- The consistency step gives 0.801 ach and 20.999 °C after 4 iterations (6 engine runs).
- B = [[1.01, 0.01], [−0.89, 1.03]]: in the dynamic engine a change of infiltration moves the
  bridge's set-point estimate.

Against the same truth, Monthly_SS without the step gives 0.74 ach and 21.4 °C, and flags the
season-start month.

`model_form.csv` is written for every engine. It holds measured, engine and bridge values per
month, with the engine's standardised residual. `checks.json` flags:
- `engine_differs_from_bridge` (more than 5 %, dynamic engines);
- `engine_large_residual`;
- `engine_residual_autocorrelation`.

### Coefficient bridge (B5)

When only the coefficients of a `dt-inverse-models` 5p_monthly fit are available (for example
data shared as parameters), set `bridge.target: "inverse_artifact"` and point
`bridge.inverse_artifact` to the inverse run folder:

```json
"bridge": {"meter_efficiency_relative_sd": 0.0, "target": "inverse_artifact", "inverse_artifact": "../inverse_2023"}
```

**How it works:**
- The auxiliary model of both sides is the 5P regression on the artifact's training months and
  monthly mean temperatures, **with the artifact's change points held fixed**. For the artifact
  it returns its own base and slopes; for the bridge prediction it is a smooth function of the
  parameters.
- A Gauss–Newton step matches base, heating slope (and cooling slope when present). The
  change points carry the set-point information by being fixed at the measured values.
- A coarse change-point grid in the artifact (above 0.1 °C, warned) costs efficiency, not
  consistency. Noise-free tests recover the truth exactly with grids of 0.1 and 0.5 °C.
- For (infiltration, set point) the start is the analytic type 1 bridge of Tronchin et al.
  (2019), reported in `estimate.json` → `analytic_start`. It is approximate (in the test: 1.0 ach
  and 20.1 °C against a truth of 0.8 and 21.0); the iterations remove the gap.

**Limits:**
- Monthly engines only; with a dynamic engine, calibrate on the meter with the consistency
  step.
- No sub-meters and no priors.
- At most as many parameters as features.
- The measured series is still required, for the holdout scores.
- Uncertainty is **not available**: the 5p_monthly artifact carries no coefficient
  covariance.
- OpenDSM artifacts are refused, because their segment-specific coefficients do not map onto
  these features.

### Reference-year result and band (B6)

The calibrated simulation on the **reference year** (the setup's own `weather_epw` and
`calendar_year`) is the normalised result. Its value at the estimate is the reference run, the
same run as `frozen_run`. B6 adds its uncertainty:

- **Sensitivity** J_ref = ∂E_ref/∂θ, monthly and annual, for every metered series and for the
  useful heating and cooling.
  - Monthly engines: by the bridge algebra on the reference year (preparations, no engine
    run). The series follow the attribution of the reference run itself.
  - Other engines (Dynamic_RC): the balance paths are linearised from one engine run per
    parameter on the reference year, counted in the budget.
- **Statistical band:** u_stat² = J_ref · Cov · J_refᵀ, 95 % with t(0.975; dof). This is the
  band of the expected value (the parameters' uncertainty), not of a single year's
  consumption.
- **Meter efficiency (Type B):** the result recalculated at the two Type B estimates, with the
  meter coefficients scaled by 1 ∓ s. Half the difference is a standard uncertainty, because
  s is a relative standard deviation. After the consistency step the Type B estimates are
  mapped through the binding matrix. When `heating_generation_scale` is calibrated, the term
  is in the posterior instead.
- **Combined:** u_c = √(u_stat² + u_B²), 95 % with the same t. This is conservative, since the
  Type B term has infinite degrees of freedom.

Both the meter energy and the useful heat are reported, on purpose. The calibration
reproduces the measured consumption, so an error in the generation efficiency moves the
useful heat much more than the meter energy. On the parametric example the useful-heat Type B
term is 40–80 times the meter one (2 300 in the [worked example](bridge_calibration_example.md)).
Read the meter band for the normalised consumption and the useful-heat band for the demand.

**What the band does not contain.** Model form and the weather approximation are reported
with their size where known, never added to the band:

- Monthly engines: the engine is the bridge algebra, so the estimate carries no engine bias.
  Model-form error against the building shows only in the residual checks and the holdout.
- **Dynamic engines (Dynamic_RC):** the consistency step removes the bias of the auxiliary
  estimate. The model-form uncertainty of the engine against the building is not in the band
  and **may be larger than it**: dynamic start-up, schedules, and the partial-operation months
  excluded from the rows. The output says so and gives the reference-year result at the
  auxiliary (bridge-only) estimate as an indicator of its size. On the 5R1C test truth that
  indicator is 5 800 kWh (2.1 % of the annual gas), against a combined u_c of 8 700 kWh. Read
  the band of a dynamic engine as a **lower bound** of the total uncertainty.

**Cross-check with the inverse normalisation** (`bridge.reference_check`, optional): the
predictions of a `dt-inverse-models` run on the reference weather (`operation: predict`, or a
fit whose months are the reference year). The annual totals of the main series are compared:
**consistent** if |ΔE| ≤ 1.96·√(u_c,bridge² + sd_inverse²), otherwise **inconsistent**, which is a
warning (`reference_check_inconsistent`), not an error.

The inverse models write no prediction uncertainty. One can be given as
`reference_check.annual_sd_kWh`; it is never assumed. Without it the test uses the bridge
uncertainty alone. The meter band is narrow, so a structural difference of the regression of
1–2 % is then flagged (the worked example: 5P −1.4 %, flagged).

Outputs: `bridge/reference_annual.json` (annual values, bands, sensitivities, lumped values with
intervals, method, model-form and weather notes), `bridge/reference_monthly.csv` (the same per
month) and `bridge/reference_check.json` (`not_requested` without a check).

### Calibration card (B7)

`calibration_card.json` and `calibration_card.md`, in the output root, are written for every
bridge run and listed in `output_hashes`. Every number is copied from the file named in its
`files` section; the card computes nothing new. Sections:

- data situation: periods, weather sources and approximations, months used and not used with
  reasons, identifiable groups;
- parameters (prior, estimate, standard error, marginal interval, shrinkage) and the joint
  region (half-axes, directions, correlation);
- lumped values on the reference year with intervals;
- the uncertainty budget of the annual meter energy (statistical, meter efficiency, weather
  approximation, model form, partial months), each line saying whether it is in the band;
- the reference-year result, its notes and the cross-check;
- the consistency step (B4), the checks, the holdout and the frozen-run reproduction.

How to read it, on a case with a known answer:
[bridge calibration worked example](bridge_calibration_example.md); for a new building with two years of monthly meter data, the [case-study workflow](case_study_workflow.md) and its template `templates/case_study/CASE_ID/`.

### Sub-meters: additional equations

`bridge.submeters` adds series of the same building, from a separate observations file
with the main series' clock:

```json
"submeters": {"observations": "data/submeters.csv",
              "series": {"1/ahu_heat": {"building_id": "1", "simulated_column": "ahu_heating_kWh",
                                        "description": "heat meter on the AHU coil"}}}
```

Each sub-meter is attributed and verified like the main meter and enters the same
objective with its own variance. The columns are any `energy_monthly.csv` column that can
be attributed:

| Column | Typical meter | Adds |
|---|---|---|
| `zone_heating_kWh`, `ahu_heating_kWh` (also cooling) | Heat meter on the emitter circuit or the AHU coil | Separates zone and AHU, independent of generation efficiency |
| `<path>_delivered_kWh` | Fuel or electricity sub-meter of one service | The same, through that service's efficiency chain |
| `gross_<carrier>_kWh`, `imported_<carrier>_kWh`, `gross_electricity_kWh` | A second carrier (for example the electricity meter beside the gas meter) | The cooling paths, which depend on infiltration |
| `dhw_kWh`, `dhw_delivered_kWh` | DHW heat or fuel meter | The DHW term: informs `dhw_scale` (rows `independent_of_parameters` otherwise) |
| `appliances_kWh` | Appliance meter | No information on the present parameters |

Effects measured in the tests (3 % noise):
- the AHU heat meter on Test building 1 reduces the set-point standard error;
- the electricity meter on the parametric example reduces the infiltration standard error.

### Configuration

| Field | Meaning |
|---|---|
| `periods` | List of `{year, weather: {epw: path}}` or `{year, weather: {monthly_mean_csv: path}}`. With monthly means (`period,temperature_C`), the reference EPW is written with each month's dry bulb and dew point shifted to the measured mean, solar from the reference year. It is flagged `weather_approximation`; acceptable for monthly engines. Years must be non-leap (the forward tool's 8760-hour contract) |
| `bridge.meter_efficiency_relative_sd` | **Required** (0 = known). The heating-path coefficients of every non-useful series are scaled by 1 ∓ s and the estimate repeated (replaced by the posterior when `heating_generation_scale` is calibrated). The half-range is the Type B term, combined with the statistical one in `estimate.json` |
| `bridge.weighting`, `bridge.relative_meter_sd` | `ols` (default) or `wls_relative` with σ_rel |
| `bridge.covariance` | `auto` (default), `robust` (HC3 sandwich) or `model` (above) |
| `bridge.partial_months` | `auto` (default), `exclude`, `keep` |
| `bridge.max_iterations` | 1–50 (default 8) |
| `bridge.consistency`, `bridge.consistency_iterations` | `auto` (default: on for engines other than Monthly_SS and Monthly_SS_VBDD), `on`, `off`; 1–20 iterations (default 6). The budget must cover one more engine run per period |
| `bridge.target`, `bridge.inverse_artifact` | `meter` (default) or `inverse_artifact` with the inverse run folder (above) |
| `bridge.submeters` | Optional, above |
| `bridge.reference_check` | Optional: a `dt-inverse-models` predictions file (or its folder) on the reference weather, or `{predictions, model_id, annual_sd_kWh}` (B6) |

Run budget: 3 runs per period plus the reference run; one more per period with the consistency
step; one more per parameter for engines other than the monthly ones (B6 sensitivity).

The setup's own weather is the **reference year**: `frozen_run` and the candidate's run use
it. Each period gets one forward run at the estimate. Those runs give the training and
holdout scores (`holdout.json`, the same acceptance rules) and are checked against the
bridge prediction.

### Outputs (`bridge/`)

| File | Content |
|---|---|
| `estimate.json` | Estimate, standard errors, covariance, correlation, dof, marginal and joint 95 % regions, condition number, χ² (WLS), information share without zone heating, Type B, closed-form cross-check, stop reason |
| `rows.csv` | Every series and month: reason, measured, predicted, residual, standardised residual |
| `attribution.csv` | a and b per series, month and year |
| `verification.json` | Attribution against the perturbed runs, bridge paths against Monthly_SS, engine against bridge |
| `lumped.json` | Per period: H at full availability, degree-day-weighted balance temperature, useful gains (W and W/m²), annual paths |
| `checks.json` | Warnings (none stops the run): bound active, correlation above 0.95, condition number above 30, set point outside 15–26 °C, gains outside 0–25 W/m², residual autocorrelation, standardised residuals above 3, χ² misfit, information share, excluded-month residuals, weather approximation, `excluded_month_misfit`, `holdout_outside_prediction_band`, `consistency_unreliable`, engine flags, `reference_check_inconsistent` |
| `holdout_band.json` | Holdout months against the 95 % prediction band (D2) |
| `reference_annual.json`, `reference_monthly.csv`, `reference_check.json` | Reference-year result, bands and cross-check (B6) |
| `iterations.csv`, `periods.json`, `weather/`, `attribution/`, `runs/`, `prepared/`, `reference/` | Iterations; period sources and shifts; shifted EPWs; attribution runs; per-period and reference runs; preparation cache of this calibration; B6 engine runs (dynamic engines) |

**Closed-form cross-check.** For exactly (`infiltration_ach`, `heating_setpoint_C`) on
one series, the linear regression of
(E − b − AHU − cooling)/a_zone + ηG − o on f and −f·θ̄ₑ gives H·θ_h and H directly. It
uses the known terms at the estimate (Vesterberg's form) and must agree with the estimate.

### Limits of this version

- One building and one main meter, plus its sub-meters.
- Monthly rows.
- Heating-side parameters only (the groups above). Cooling paths enter through the
  attribution, but no cooling parameter is calibrated.
- Gaussian priors only (no hierarchical or portfolio priors, no default prior library).
- The reference-year band holds the parameter and meter-efficiency uncertainty only; model
  form and the weather approximation are reported beside it (for a dynamic engine the band is
  a lower bound). The B6 sensitivity of a dynamic engine is linear in the parameters.
- The inverse models write no prediction uncertainty: the cross-check uses the bridge band
  alone unless `annual_sd_kWh` is given.
- The consistency step needs (2 + P) engine runs per period beyond the minimum: about 6 s
  each for a three-zone 5R1C year.
- `dhw_scale` on a meter that carries solar-thermal DHW can be refused (D5). A step of the DHW
  demand can switch a month between collector-limited and demand-limited, so the meter is
  not linear in it. The refusal says so; fix `dhw_scale` or use a DHW meter without the
  solar-thermal netting.
- The excluded-month check (D3) separates misfits of about 5 % and more; misfits at the level
  of the meter noise are not separable.
- Synthetic verification only: no measured building has been calibrated with it yet.
