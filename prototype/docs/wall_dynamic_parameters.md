# Dynamic parameters of building components: ISO 13786 and VDI 6007-1

The thermal mass seen by each RC network is derived from the layered
constructions with periodic (harmonic) heat-conduction theory. Two standards
are used, for two different networks, but they describe the **same physics**.
Since 12 November 2026 both are computed by one implementation,
[`common/wall_dynamics.py`](../src/dt_prototype/common/wall_dynamics.py).

| Network | Quantity | Standard | Function | Period | Surface films |
|---|---|---|---|---|---|
| 5R1C dynamic, Monthly_SS (and VBDD/simplified inputs derived from it) | κ of the room face → C_m, A_m | ISO 13786, used by ISO 13790 | `iso13790_capacity_kappa` (= `iso13786_kappa(..., surface_resistances=False)`, room face) | 24 h | Excluded since 0.7.0 (ISO 13790 G.7; included in 0.6.0) |
| 7R2C dynamic | R1, C1 (C1_korr for exterior components) | VDI 6007-1 | `vdi6007_surface_params` | 2 or 7 days (retained rule) | Excluded (network carries α resistances) |

## 1. Layer order: storage versus calculation

- **Storage (data contract, unchanged):** `ConstructionSpec.layers` and the JSON
  libraries list layers **outside → inside**.
- **Calculation:** both standards number layers from the **room face**:
  ISO 13786 has layer 1 on the internal side 1; VDI 6007-1 places x = 0 on the
  evaluated face, and TEASER stores layer 0 as the room side.
- `room_first(construction)` is the single conversion point. No other code may
  reverse layers. `face="far"` is available where the opposite face is needed
  explicitly. (The 5R1C `IntFloor` far-face choice of 0.6.0 was removed in 0.7.0:
  every surface is read from its own room face, section 6a.)

## 2. One homogeneous layer

For thickness d, conductivity λ, density ρ and specific heat c_p, with
r = d/λ, c = ρc_pd, ω = 2π/T, penetration depth δ = √(λT/(πρc_p)) and

\[
\xi=\frac{d}{\delta}=\sqrt{\tfrac12\,\omega\,r\,c}.
\]

Write ch = cosh ξ, sh = sinh ξ, cs = cos ξ, sn = sin ξ.

**VDI 6007-1, eqs. (1)–(4)** (state at x = 0 expressed through the state at x = d):

\[
\begin{pmatrix}\vartheta(0)\\ q(0)\end{pmatrix}=A_v\begin{pmatrix}\vartheta(d)\\ q(d)\end{pmatrix},\qquad
A_v=\begin{pmatrix}
ch\,cs+i\,sh\,sn & \dfrac{r}{2\xi}\big[(ch\,sn+sh\,cs)+i(ch\,sn-sh\,cs)\big]\\[2mm]
\dfrac{\xi}{r}\big[-(ch\,sn-sh\,cs)+i(ch\,sn+sh\,cs)\big] & ch\,cs+i\,sh\,sn
\end{pmatrix}.
\]

VDI 6007-1 eq. (2) writes the same complex matrix as a real 4×4 matrix
(blocks [[Re, Im], [−Im, Re]]); TEASER uses that real form. The software uses
the equivalent complex 2×2 form.

**ISO 13786** (state at side 2 expressed through side 1, opposite flux sign):

\[
\begin{pmatrix}\hat\theta_2\\ \hat q_2\end{pmatrix}=Z_v\begin{pmatrix}\hat\theta_1\\ \hat q_1\end{pmatrix},\qquad
Z_v=\begin{pmatrix}
ch\,cs+i\,sh\,sn & -\dfrac{\delta}{2\lambda}\big[sh\,cs+ch\,sn+i(ch\,sn-sh\,cs)\big]\\[2mm]
-\dfrac{\lambda}{\delta}\big[sh\,cs-ch\,sn+i(sh\,cs+ch\,sn)\big] & ch\,cs+i\,sh\,sn
\end{pmatrix}.
\]

Because ξ, δ/(2λ) = r/(2ξ) and λ/δ = ξ/r are identical, **Z_v = A_v⁻¹**
(det A_v = 1): Z11 = A22, Z22 = A11, Z12 = −A12, Z21 = −A21.

## 3. Multilayer component and surface films

Massless surface resistances are 2×2 matrices of the same family:
S(R) = [[1, R], [0, 1]] in the VDI direction, and Z_s = S(R)⁻¹ = [[1, −R], [0, 1]] in ISO.

| | ISO 13786 | VDI 6007-1 / TEASER | Software (`chain_matrix`) |
|---|---|---|---|
| Composition | Z = Z_s2 Z_N ⋯ Z_1 Z_s1 | A = A_1 A_2 ⋯ A_N | A = S(R_room) A_1 ⋯ A_N S(R_far), room layer first |
| Mapping | internal side 1 → external side 2 | far face → room face (x = 0) | far face → room face |
| Films | R_si on side 1, R_se on side 2 | none (separate network resistances) | `r_room`, `r_far` arguments; ISO passes R_si/R_se, VDI passes none |

With films, the software matrix is exactly the inverse of the ISO matrix:
A = Z⁻¹. One routine therefore yields both standards' quantities.

## 4. Derived quantities

With the opposite face held at constant temperature, the impedance of the
storage seen from the room face is

\[
Z_{room}=\frac{A_{12}}{A_{22}-1}=R_1+\frac{1}{j\omega C_1},\qquad
Z_{far}=\frac{A_{12}}{A_{11}-1}.
\]

**ISO 13786 periodic areal heat capacities** (T = 24 h; `iso13786_kappa` includes the
films by default, the component definition of ISO 13786; the 5R1C mass uses the room-face
value without films, section 6a):

\[
\kappa_1=\frac{T}{2\pi}\left|\frac{Z_{11}-1}{Z_{12}}\right|=\frac{1}{\omega\,|Z_{room}|},\qquad
\kappa_2=\frac{T}{2\pi}\left|\frac{Z_{22}-1}{Z_{12}}\right|=\frac{1}{\omega\,|Z_{far}|}.
\]

ISO 13790 then uses C_m = Σ κ_j A_j and A_m = C_m² / Σ κ_j² A_j for the 5R1C
mass node and for the monthly time constant.

**VDI 6007-1 component parameters** (films excluded, per area, then scaled by A):

\[
R_1=\frac{(\mathrm{Re}A_{22}-1)\mathrm{Re}A_{12}+\mathrm{Im}A_{22}\mathrm{Im}A_{12}}{(\mathrm{Re}A_{22}-1)^2+(\mathrm{Im}A_{22})^2}=\mathrm{Re}\,Z_{room},\qquad
C_1=\frac{(\mathrm{Re}A_{22}-1)^2+(\mathrm{Im}A_{22})^2}{\omega\,[\mathrm{Re}A_{12}\mathrm{Im}A_{22}-(\mathrm{Re}A_{22}-1)\mathrm{Im}A_{12}]}=\frac{-1}{\omega\,\mathrm{Im}Z_{room}}.
\]

Exterior (asymmetrically loaded) components use the corrected capacity

\[
C_{1,korr}=\frac{1}{\omega R_1}\,
\frac{R_{wall}-\mathrm{Re}A_{12}\mathrm{Re}A_{22}-\mathrm{Im}A_{12}\mathrm{Im}A_{22}}
{\mathrm{Re}A_{22}\mathrm{Im}A_{12}-\mathrm{Re}A_{12}\mathrm{Im}A_{22}},\qquad R_{wall}=\sum r_v .
\]

The period is chosen between 2 and 7 days by the rule retained from the
original reference implementation: compute both, then take 2 days when
R1(2)/R1(7) > 0.99 and C1(2)/C1(7) < 0.95, or when both ratios are below 0.95
and differ by more than 0.3; otherwise 7 days. TEASER uses a fixed 7 days by
default. Component values are then combined in parallel per group with
`impedance_parallel` (5-day period) and enter the 7R2C network (VDI 6007
eqs. 26–31 as implemented in `model_7r2c.py`).

## 5. Similarities and differences in the software

| Aspect | ISO 13786 → 5R1C / Monthly_SS | VDI 6007-1 → 7R2C |
|---|---|---|
| Physics | 1D periodic conduction, identical layer matrices (inverse relation) | Same |
| Face evaluated | Room face for all surfaces (0.6.0: `IntFloor` used the far face) | Room face for all components (IW and AW) |
| Surface films | Excluded since 0.7.0 (the network carries H_tr,ms and H_tr,is); included in 0.6.0 | Outside the matrix, in the network |
| Period | 24 h | 2 or 7 days (retained rule) |
| Output | Areal capacity κ [J/(m²K)] | Resistance R1 [K/W] and capacitance C1 [J/K] |
| Asymmetric exterior loading | Not distinguished | C1_korr for exterior components |
| Aggregation | Σ κA (capacity) and A_m | Complex-impedance parallel combination |
| Use of the result | One mass node, H_tr,ms = 9.1 A_m | Two capacitors (AW, IW) with R1 and R_rest |

The same construction can therefore show a larger 7R2C C1 than its ISO κ·A:
the longer VDI period lets more of the layer participate (in 0.6.0 the surface film
in κ reduced the 5R1C value further, section 6a).

## 6. Correction of 12 November 2026 and verification

| Before | After |
|---|---|
| Two duplicated ISO routines placed R_si beside the outer layer and R_se beside the room; κ_int of external elements was overestimated ×1.16–2.13 | One shared routine, films on the correct faces; equal to an independent ISO 13786 implementation to 1e-10 |
| VDI routine had TEASER's exact algebra but read the stored outside → inside list, so it returned outdoor-face R1/C1 | Room-face R1/C1; equal to TEASER's `calc_equivalent_res` (re-implemented in the norm's 4×4 form) at the period chosen by the retained rule |
| The two routines disagreed on which end of the list faced the room | Both use `room_first`; tests require mass-inside walls to give the larger room-side capacity in both methods |

Unchanged on purpose: the 2/7-day period rule, the 5-day parallel combination,
the 7R2C network equations and the 5R1C `IntFloor` far-face choice (its films
are equal on both faces, so only orientation matters; confirm its intent
separately). The `IntFloor` choice and the films in the 5R1C κ were changed on
15 November 2026 (section 6a).

Evidence: [`tests/Dynamic_RC/test_wall_dynamics_and_corrections.py`](../tests/Dynamic_RC/test_wall_dynamics_and_corrections.py)
(independent ISO 13786 and TEASER/VDI oracles, inverse relation, thin-layer and
massless limits, fixed regression values) and
[`reports/review_20261112/vdi_teaser_convention_check.py`](../reports/review_20261112/vdi_teaser_convention_check.py).
Impact on the example results is recorded in the
[corrections record](physics_corrections_20261112.md).

## 6a. Check against the ISO 13786 and ISO 13790 texts (15 November 2026)

With UNI EN ISO 13786:2008 and UNI EN ISO 13790:2008 (WP17a,
[report](../reports/wp17a_5r1c_capacity_20261115/README.md)):

- `iso13786_kappa` reproduces Annex D Example 1 (κ₁ = κ₂ = 224 kJ/(m²K) without surface
  resistances; 86 and 171 kJ/(m²K) with them) and Example 2 (82 and 12 kJ/(m²K)), tested in
  `tests/test_iso13786_examples.py`.
- ISO 13790 Eq. (65) and (66) for A_m and C_m are implemented as written, at 24 h (Table 11).
- **Two choices of 0.6.0 differed from ISO 13790**: the 5R1C κ included R_si and R_se,
  whereas clause G.7 says the procedures ignore the surface-resistance correction and
  ISO 13786 says to omit the boundary layers where they are modelled separately (the 5R1C
  network has H_ms = 9.1 A_m); and IntFloor was read from its ceiling face like IntCeiling,
  so a slab inside a zone counted its ceiling face twice and its floor face never (ISO 13786
  Annex A counts both faces).
- These choices, not the period, explain most of the difference from 7R2C: for the BESTEST
  900 wall, 61.8 kJ/(m²K) with films at 24 h, 108.4 without films, 132.1 without films at
  7 days, 137.9 by VDI 6007.

**Correction of 15 November 2026 (WP17b, owner's decision;
[evidence](../reports/wp17b_5r1c_capacity_20261115/README.md)).** Both 5R1C models compute
C_m and A_m with `iso13790_capacity_kappa`: the ISO 13786 detailed κ at 24 h, **without
surface resistances**, of the **room face of every surface**. A slab inside a multi-storey
zone appears as an `IntFloor` surface (room face = floor finish; its construction is the
flipped `IntCeiling` stratigraphy) and an `IntCeiling` surface (room face = ceiling), so
both faces count once. `iso13786_kappa` keeps the films by default (component definition)
and takes `surface_resistances=False`. No setting was added: the 0.6.0 method is not
selectable; `scripts/investigations/capacity_5r1c.py` reproduces it (variant C0) for
comparison. Effect: BESTEST 900 capacity 7.7 → 12.5 MJ/K; five example buildings 166 →
316 kJ/(K m²) of floor on average (7R2C 529); BESTEST and five-building results in
[validation status](validation_status.md). Tests: `tests/test_5r1c_capacity_iso13790.py`.

## 7. Sources and limits

- VDI 6007 Blatt 1:2015 (DE/EN), §6.3 eqs. (1)–(4) and Figure 1 were checked in
  the available preview. The multilayer composition, the R1/C1/C1_korr
  extraction and the period rule are beyond that preview; they were verified
  against the open-source TEASER implementation (RWTH-EBC,
  `teaser/logic/buildingobjects/buildingphysics/wall.py`, `Wall.calc_equivalent_res`,
  read 12 November 2026) and against the analytic meaning of A12/(A22 − 1).
- ISO 13786:2017 transfer-matrix and areal-capacity definitions, with side 1 internal.
- Agreement with these references verifies the implementation, not measured
  building behaviour or normative compliance.
