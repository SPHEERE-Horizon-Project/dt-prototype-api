"""Dynamic wall parameters for the RC thermal networks.

The periodic component parameters come from ONE shared chain-matrix
implementation, :mod:`dt_prototype.common.wall_dynamics`:

- :func:`iso13790_kappa` - ISO 13786 periodic areal heat capacities
  k_int / k_ext (24 h, surface films included unless ``surface_resistances=False``);
- :func:`iso13790_capacity_kappa` - room-face kappa without surface films, the
  value the 5R1C mass C_m uses (ISO 13790 G.7; corrected 15 Nov 2026);
- :func:`vdi6007_surface_params` - VDI 6007-1 room-side R1/C1 of one surface
  (films excluded, 2- or 7-day period) for the 7R2C network.

Both evaluate the construction with the room face first; storage order is
outside -> inside. Correction of 12 Nov 2026: the former local copies placed
the ISO films on the wrong faces and evaluated VDI R1/C1 at the outdoor face
of multilayer components (see docs/wall_dynamic_parameters.md).

The network helpers below are unchanged ports of the retained reference
(``reference_building._VDI6007_auxiliary_functions``):
:func:`impedance_parallel`, :func:`tri2star`, :func:`long_wave_radiation`.
All functions are pure (no side effects, NFR-04). SI units.
"""

from __future__ import annotations

import numpy as np

from dt_prototype.common.wall_dynamics import (  # noqa: F401  (re-exported API)
    iso13786_kappa as iso13790_kappa,
    iso13790_capacity_kappa,
    vdi6007_surface_params,
)


def impedance_parallel(R: np.ndarray, C: np.ndarray, t_ra: float = 5.0) -> tuple[float, float]:
    """Equivalent (R1, C1) of surfaces in parallel via complex impedances
    (VDI 6007 eq. 22; reference period ``t_ra`` days), as in the retained reference.

    Parameters
    ----------
    R, C : numpy.ndarray
        Per-surface resistances [K/W] and capacitances [J/K].
    t_ra : float
        Reference period [days].

    Returns
    -------
    tuple of float
        Equivalent ``(R1, C1)``.
    """
    omega = 2.0 * np.pi / (86400.0 * t_ra)
    z = R + 1j / (omega * np.asarray(C))
    z_eq = 1.0 / np.sum(1.0 / z)
    return float(np.real(z_eq)), float(1.0 / (omega * np.imag(z_eq)))


def tri2star(t1: float, t2: float, t3: float) -> tuple[float, float, float]:
    """Triangle → star transformation of three resistances (VDI 6007)."""
    total = t1 + t2 + t3
    return t2 * t3 / total, t1 * t3 / total, t2 * t1 / total


def long_wave_radiation(theta_a: np.ndarray, ssw: float = 1.0) -> tuple[np.ndarray, ...]:
    """Sky/ground long-wave irradiance and equivalent temperatures (VDI 6007),
    as in the retained reference.

    Parameters
    ----------
    theta_a : numpy.ndarray
        Outdoor air temperature [°C].
    ssw : float
        Clear-sky factor [0-1] (1 = clear sky).

    Returns
    -------
    tuple of numpy.ndarray
        ``(E_atm, E_ground, theta_ground, theta_sky)``: irradiance from the
        sky vault and ground [W/m2], ground and sky equivalent temperatures
        [°C].
    """
    t_k = 273.15 + theta_a
    ea_1 = 9.9 * 5.671e-14 * t_k**6
    alpha_l = 2.30 - 7.37e-3 * t_k
    alpha_m = 2.48 - 8.23e-3 * t_k
    alpha_h = 2.89 - 1.00e-2 * t_k
    cloud = (1.0 - ssw) / 3.0
    ea = ea_1 * (1 + (alpha_l + (1 - cloud) * alpha_m + ((1 - cloud) ** 2) * alpha_h) * cloud**2.5)
    ee = -(0.93 * 5.671e-8 * t_k**4 + (1 - 0.93) * ea)
    theta_ground = ((-ee / (0.93 * 5.67)) ** 0.25) * 100.0 - 273.15
    theta_sky = ((ea / (0.93 * 5.67)) ** 0.25) * 100.0 - 273.15
    return ea, ee, theta_ground, theta_sky
