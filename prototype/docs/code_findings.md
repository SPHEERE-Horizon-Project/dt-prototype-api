# Remaining development gaps

For the current structural assessment and priorities, see the
[11 November architecture review](critical_review_20261111.md). The dated
discussion below records earlier model-development findings.

## Physics deviations of the 12 November 2026 review — corrected in v0.6.0

The [engineering review](review_20261112.md) found these deviations; all were
corrected the same day ([record](physics_corrections_20261112.md),
[methods](wall_dynamic_parameters.md)):

- ISO 13786 films and VDI 6007 orientation: one shared `common/wall_dynamics.py`, tested against independent ISO 13786 and TEASER oracles.
- Opaque solar/sky terms now use the air-to-air U_c.
- `pv_battery` dispatch now closes PV-side, load-side and storage balances exactly.
- 5R1C operative temperature uses ISO 0.3/0.7 weights; the native collector uses the shared EN ISO 9806 form.

The verified v0.6.0 workbook edition is in `spreadsheets/v0.6.0/`. Still open:
confirm the intent of the retained 5R1C `IntFloor` far-face choice. **Resolved
15 November 2026 (WP17b):** the choice counted the ceiling face of internal slabs twice;
every surface now uses its room face (ISO 13786 Annex A), and the 5R1C capacity omits the
surface resistances (ISO 13790 G.7). Current workbook edition: `spreadsheets/v0.7.0/`.

Current implementation: [24 October 2026 — optional archive](validation_archive.md),
following the [22 October review — optional archive](validation_archive.md).
The run instructions for all current paths are [here](<running_forward_and_inverse.md>).

The [15 October 2026 code audit — optional archive](validation_archive.md) records corrected input,
asset-assessment, standalone-module and reproduction-tool defects. The expanded
322-test suite and a fresh 318-table energy reproduction passed. The items below
remain model-development limitations rather than defects corrected by that audit.

Current extension status: the [shared energy layer](<shared_energy_layer.md>) and
[monthly energy workbooks](<workbook_instructions.md>) now cover service conversion,
carriers, renewables and impacts. The limitations below remain physical/model
development questions. Monthly ISO-factor provenance, measured validation,
storage and more complex dispatch remain future work; spreadsheet agreement
does not resolve them.

The refactor removes package/input duplication and adds independent commands with shared inputs. It preserves these observed limitations:

- Dynamic and monthly cooling differ materially; closeness of annual heating does not establish accuracy. Use the saved component/monthly plots to investigate controls, gains, mass and AHU assumptions.
- Enabling plants changes emitter convective/radiative fractions and can therefore change useful demand. A future systems separation must preserve this behaviour explicitly before changing it.
- AHU conditioning can operate outside the zone heating season when airflow is scheduled. Confirm intended availability before changing the baseline.
- Signed net AHU loads do not expose every coil/reheat/latent component for all possible humidity-control settings. Current comparison uses the supplied cases.
- Weather processing supports a full 8,760-record non-leap year. Leap-year requests and missing/sentinel values in consumed weather fields now fail clearly; full leap-year support and independent solar-reference coverage remain future work.
- Ground treatment is a retained 0.7-U approximation; simplified mass classes, airflow and gain aggregation deliberately differ from detailed models.
- Optional [adiabatic surface overrides](<adiabatic_boundaries.md>) now allow selected boundaries without retyping their construction. Zones remain uncoupled; arbitrary geometry cuts, adjacent-space temperatures and fully enclosed dynamic networks remain future work.
- Initial state is 15 degrees C without a new warm-up procedure. Plant sizing changes carrier energy even where sensible loads match.
- The historical Monthly_SS_simplified calibration path is retained for compatibility. Current measured-meter work uses `Inverse_models`, exposing the retained monthly 5P fitter and OpenDSM billing/hourly with explicit train/validation and prediction contracts.
- The [OpenDSM compatibility layer](<opendsm_compatibility.md>) resolves the native zero-coefficient hourly-metrics exception for buildings 1 and 18. All requested fits complete; native qualification warnings remain inspectable. Native uncertainty is still missing in these supplied cases and has not been recalibrated.
- The common thermal CLI isolates per-building solver failures, but preprocessing still fails early on malformed district inputs. Study-level verified resumability is implemented; shared-energy per-building recovery and 10/100/1,000-building benchmarks remain future work.
- CLI detail/mapping paths and 5P figure filenames are now bounded and hashed. Keep output roots reasonably short; the operating system can still limit total path length.
- Provenance/licence and normative-standard evidence remain incomplete. No compliance or empirical accuracy claim is made.

These findings do not justify changing physical assumptions during a structural cleanup. They are inputs to the next development stage.

The September audit's resolved defects remain protected by regression tests and
[development guidance](<development.md>) for the remaining web-platform work.
