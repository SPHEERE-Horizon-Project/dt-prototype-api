"""Periodic (dynamic) parameters of layered building components.

One chain-matrix implementation serves both standards used by the thermal models:

- **ISO 13786** periodic areal heat capacities kappa (internal/external), used for
  the 5R1C mass C_m of ISO 13790 (``Dynamic_RC`` 5R1C and ``Monthly_SS``);
- **VDI 6007-1** room-side equivalent R1/C1 of each component, used by the 7R2C
  network (``Dynamic_RC`` 7R2C), with the asymmetric-load correction for
  exterior components.

Layer-order convention (read this before changing anything)
-----------------------------------------------------------
*Storage*: ``ConstructionSpec.layers`` are listed **outside -> inside** (data
contract of the JSON libraries; unchanged).

*Calculation*: every function here works on the stack **room face first**
(inside -> outside). This is the numbering of ISO 13786 (layer 1 = internal
side 1) and of TEASER/VDI 6007 (layer 0 = room side). :func:`room_first` is the
only place that converts the storage order; do not reverse layers elsewhere.

Chain matrix (VDI 6007-1 eq. (1)-(4) direction)
-----------------------------------------------
For a layer with r = d/lambda [m2K/W], c = rho c_p d [J/(m2K)], omega = 2 pi / T
and xi = sqrt(omega r c / 2)::

    [theta(x=0); q(x=0)] = A_v [theta(x=d); q(x=d)]
    A_v = [[ch cs + i sh sn,            r/(2 xi) (ch sn + sh cs + i (ch sn - sh cs))],
           [xi/r (-(ch sn - sh cs) + i (ch sn + sh cs)),   ch cs + i sh sn       ]]

(ch = cosh xi, sh = sinh xi, cs = cos xi, sn = sin xi). For the component,
``A = S(R_room) A_1 A_2 ... A_N S(R_far)`` with the room-facing layer first and
``S(R) = [[1, R], [0, 1]]`` a massless surface film. Then x = 0 is the room face.

ISO 13786 writes the same physics in the opposite direction
(``[theta_2; q_2] = Z [theta_1; q_1]``, side 1 internal, opposite flux sign):
``Z = A^-1``, i.e. ``Z11 = A22, Z22 = A11, Z12 = -A12, Z21 = -A21`` (det A = 1).

Storage impedance of a face with the opposite face held isothermal:
``Z_room = A12 / (A22 - 1) = R1 + 1/(j omega C1)`` and ``Z_far = A12 / (A11 - 1)``.

- ISO 13786: ``kappa_1 = 1 / (omega |Z_room|) = T/(2 pi) |(Z11 - 1)/Z12|``,
  T = 24 h; kappa_2 uses ``Z_far``. :func:`iso13786_kappa` includes the
  surface films by default (component definition, clause 7); the 5R1C mass
  uses :func:`iso13790_capacity_kappa`, the room-face value without films
  (ISO 13790 G.7; corrected 15 Nov 2026).
- VDI 6007: ``R1 = Re(Z_room)``, ``C1 = -1/(omega Im Z_room)``, films excluded
  (they are separate convective/radiative resistances of the room network),
  T = 2 or 7 days chosen by the retained reference rule; exterior components
  use the asymmetric-load capacity ``C1_korr``.

Both quantities therefore derive from the same matrix elements. For the RC
networks both exclude the surface films; the 5R1C mass uses a 24 h period
(ISO 13790), VDI a multi-day period. See ``docs/wall_dynamic_parameters.md``
for the full comparison and the verification against TEASER and ISO 13786.
"""
from __future__ import annotations

import math

import numpy as np

from dt_prototype.common.preprocessing.archetypes import ConstructionSpec, Layer

DAY = 86400.0  # [s]
ISO13786_PERIOD = DAY  # ISO 13786 / ISO 13790: 24 h
VDI6007_PERIODS_DAYS = (2, 7)  # candidate reference periods (retained selection rule)


def room_first(construction: ConstructionSpec) -> list[Layer]:
    """Layers ordered from the room face outwards (storage is outside -> inside)."""
    return list(reversed(construction.layers))


def _stack(construction: ConstructionSpec, face: str) -> list[Layer]:
    """Layer stack starting at the evaluated face (``"room"`` or ``"far"``)."""
    if face == "room":
        return room_first(construction)
    if face == "far":
        return list(construction.layers)
    raise ValueError(f"face must be 'room' or 'far', got {face!r}")


def layer_matrix(layer: Layer, omega: float) -> np.ndarray:
    """VDI 6007-1 chain matrix of one homogeneous layer, eqs. (1)-(4).

    A massless layer (vanishing xi) reduces exactly to a pure resistance
    ``[[1, r], [0, 1]]``.
    """
    r, c = layer.thermal_resistance, layer.areal_heat_capacity
    xi = math.sqrt(0.5 * omega * r * c)
    if xi < 1e-9:
        return np.array([[1.0, r], [0.0, 1.0]], dtype=complex)
    ch, sh, cs, sn = math.cosh(xi), math.sinh(xi), math.cos(xi), math.sin(xi)
    a11 = ch * cs + 1j * sh * sn
    a12 = r / (2.0 * xi) * ((ch * sn + sh * cs) + 1j * (ch * sn - sh * cs))
    a21 = xi / r * (-(ch * sn - sh * cs) + 1j * (ch * sn + sh * cs))
    return np.array([[a11, a12], [a21, a11]])


def chain_matrix(
    layers_room_first: list[Layer],
    period_s: float,
    r_room: float = 0.0,
    r_far: float = 0.0,
) -> np.ndarray:
    """Component chain matrix ``A`` with x = 0 at the first listed (room) face.

    Parameters
    ----------
    layers_room_first : list of Layer
        Layers starting at the evaluated face (see :func:`room_first`).
    period_s : float
        Period of the harmonic excitation [s].
    r_room, r_far : float
        Optional surface (film) resistances [m2K/W] at the evaluated and the
        opposite face, treated as massless layers.
    """
    omega = 2.0 * math.pi / period_s
    matrix = np.array([[1.0, r_room], [0.0, 1.0]], dtype=complex)
    for layer in layers_room_first:
        matrix = matrix @ layer_matrix(layer, omega)
    return matrix @ np.array([[1.0, r_far], [0.0, 1.0]], dtype=complex)


def storage_impedance(matrix: np.ndarray, face: str = "room") -> complex:
    """Per-area impedance [m2K/W] of the storage seen from one face, the other isothermal."""
    diagonal = matrix[1, 1] if face == "room" else matrix[0, 0]
    return complex(matrix[0, 1] / (diagonal - 1.0))


def iso13786_kappa(construction: ConstructionSpec,
                   surface_resistances: bool = True) -> tuple[float, float]:
    """ISO 13786 internal and external periodic areal heat capacities [J/(m2 K)].

    Period 24 h; ``kappa_1 = T/(2 pi) |(Z11 - 1)/Z12|``.

    Parameters
    ----------
    construction : ConstructionSpec
        Layered construction (stored outside -> inside).
    surface_resistances : bool
        True (default): R_si on the room face and R_se on the opposite face are
        included, the component definition of ISO 13786 clause 7. False: both are
        omitted, as ISO 13786 clause 6 says where the boundary layers are taken
        into account separately and as ISO 13790 clause G.7 uses kappa_j for C_m
        (the 5R1C network carries the internal surface layer as H_tr,ms). The
        5R1C models use False (``iso13790_capacity_kappa``).

    Returns
    -------
    tuple of float
        ``(k_int, k_ext)``.
    """
    r_room = construction.r_si if surface_resistances else 0.0
    r_far = construction.r_se if surface_resistances else 0.0
    matrix = chain_matrix(room_first(construction), ISO13786_PERIOD, r_room=r_room, r_far=r_far)
    omega = 2.0 * math.pi / ISO13786_PERIOD
    k_int = 1.0 / (omega * abs(storage_impedance(matrix, "room")))
    k_ext = 1.0 / (omega * abs(storage_impedance(matrix, "far")))
    return float(k_int), float(k_ext)


def iso13790_capacity_kappa(construction: ConstructionSpec) -> float:
    """Areal heat capacity kappa_j [J/(m2 K)] of one zone surface for the 5R1C C_m.

    Used in ISO 13790 Eq. (65) and (66) (``C_m = sum kappa_j A_j``,
    ``A_m = C_m^2 / sum A_j kappa_j^2``) by both 5R1C models. ISO 13786 detailed
    method, 24 h (ISO 13790 Table 11), evaluated at the **room face** of the
    surface and **without surface resistances**: ISO 13790 clause G.7 says the
    procedures ignore the surface-resistance correction, and ISO 13786 clause 6
    omits the boundary layers where they are modelled separately (the 5R1C
    network carries them as H_tr,ms = 9.1 A_m and H_tr,is).

    Every surface is read from its own room face. A slab inside a multi-storey
    zone appears twice in the zone, as ``IntFloor`` (room face = floor finish)
    and ``IntCeiling`` (room face = ceiling), so both of its faces count once, as
    ISO 13786 Annex A requires for components inside the zone.

    Corrected 15 Nov 2026 (WP17b, ``reports/wp17b_5r1c_capacity_20261115``):
    surface resistances were included before, and ``IntFloor`` was read from its
    far (ceiling) face, so the ceiling face of internal slabs counted twice.
    """
    return iso13786_kappa(construction, surface_resistances=False)[0]


def _vdi6007_r1_c1(layers: list[Layer], net_resistance: float, area: float,
                   days: int, asymmetric: bool) -> tuple[float, float]:
    """VDI 6007 R1 [K/W] and C1 [J/K] of the first listed face for one period.

    Identical algebra to TEASER ``Wall.calc_equivalent_res`` (r1, c1, c1_korr).
    """
    omega = 2.0 * math.pi / (DAY * days)
    a = chain_matrix(layers, DAY * days)
    re22, im22 = a[1, 1].real, a[1, 1].imag
    re12, im12 = a[0, 1].real, a[0, 1].imag
    # R1 = Re[A12/(A22 - 1)] per area
    r1 = (1.0 / area) * ((re22 - 1.0) * re12 + im22 * im12) / ((re22 - 1.0) ** 2 + im22**2)
    if not asymmetric:
        # C1 = -1/(omega Im[A12/(A22 - 1)])
        c1 = area * ((re22 - 1.0) ** 2 + im22**2) / (omega * (re12 * im22 - (re22 - 1.0) * im12))
    else:
        # asymmetrically loaded (exterior) component: corrected capacity C1_korr
        c1 = (1.0 / (omega * r1)) * (net_resistance - re12 * re22 - im12 * im22) / (re22 * im12 - re12 * im22)
    return r1, c1


def vdi6007_surface_params(
    construction: ConstructionSpec, area: float, asim: bool, face: str = "room"
) -> tuple[float, float]:
    """VDI 6007-1 equivalent R1 [K/W] and C1 [J/K] of one surface.

    Evaluated at the room face by default (the R1 side of VDI 6007 Figure 1,
    TEASER ``r1``/``c1``). Surface films are not included: the 7R2C network
    carries them as separate convective/radiative resistances.

    Parameters
    ----------
    construction : ConstructionSpec
        Layered construction (stored outside -> inside).
    area : float
        Surface (opaque) area [m2].
    asim : bool
        True for asymmetrically loaded exterior components ("AW"): the corrected
        capacity C1_korr is returned. False for interior components ("IW").
    face : {"room", "far"}
        Face whose parameters are returned.

    Notes
    -----
    The reference period is chosen between 2 and 7 days by the rule retained
    from the original reference implementation (unchanged; TEASER uses a fixed
    7 days by default).
    """
    if area <= 0.0:
        area = 1e-7
    layers = _stack(construction, face)
    results = {days: _vdi6007_r1_c1(layers, construction.net_resistance, area, days, asim)
               for days in VDI6007_PERIODS_DAYS}
    # Choice of the reference period (retained reference criterion, unchanged)
    rr = results[2][0] / results[7][0]
    cr = results[2][1] / results[7][1]
    if (rr > 0.99 and cr < 0.95) or ((rr < 0.95 and cr < 0.95) and abs(rr - cr) > 0.3):
        return results[2]
    return results[7]
