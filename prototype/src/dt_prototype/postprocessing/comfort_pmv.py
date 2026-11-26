"""PMV and PPD after EN ISO 7730 (Fanger model, Annex D procedure), vectorised.

``pmv_ppd(ta, tr, vel, rh, met, clo, wme=0)`` takes arrays (or scalars) of
air temperature [C], mean radiant temperature [C], relative air speed [m/s],
relative humidity [%], metabolic rate [met], clothing insulation [clo] and
external work [met], and returns ``(pmv, ppd, valid)``.

``valid`` is False where an input lies outside the ranges of ISO 7730
clause 4 (air temperature 10-30 C, mean radiant temperature 10-40 C, relative
air speed 0-1 m/s, metabolic rate 0.8-4 met, clothing 0-2 clo, water vapour
partial pressure 0-2700 Pa) or where |PMV| > 2. The PMV is still returned
there, so a caller can see it, but the KPI layer counts those hours as not
evaluable instead of using them silently.

The kernel needs only numpy. It is checked against ``pythermalcomfort``
(``pmv_ppd_iso``, model 7730-2005) through a fixture generated in a separate
environment (``scripts/validation/make_pmv_reference.py``); the library is not
imported at run time.
"""
from __future__ import annotations

import numpy as np

LIMITS = {"ta": (10.0, 30.0), "tr": (10.0, 40.0), "vel": (0.0, 1.0), "met": (0.8, 4.0), "clo": (0.0, 2.0),
          "pa": (0.0, 2700.0), "pmv": (-2.0, 2.0)}
_MAX_ITERATIONS = 150
_EPSILON = 0.00015


def vapour_pressure(ta, rh):
    """Water vapour partial pressure [Pa] from air temperature [C] and relative humidity [%] (ISO 7730 D)."""
    ta, rh = np.asarray(ta, dtype=float), np.asarray(rh, dtype=float)
    return rh * 10.0 * np.exp(16.6536 - 4030.183 / (ta + 235.0))


def pmv_ppd(ta, tr, vel, rh, met, clo, wme=0.0):
    """PMV, PPD [%] and validity flag per element; see the module docstring."""
    ta, tr, vel, rh, met, clo, wme = np.broadcast_arrays(*(np.asarray(v, dtype=float)
                                                         for v in (ta, tr, vel, rh, met, clo, wme)))
    finite = np.isfinite(ta) & np.isfinite(tr) & np.isfinite(vel) & np.isfinite(rh) & np.isfinite(met) \
        & np.isfinite(clo) & np.isfinite(wme)
    if (vel[finite] < 0).any() or (rh[finite] < 0).any() or (clo[finite] < 0).any() or (met[finite] <= 0).any():
        raise ValueError("air speed, humidity and clothing must be non-negative and the metabolic rate positive")
    pa = vapour_pressure(ta, rh)
    icl = 0.155 * clo                       # clothing insulation [m2 K/W]
    m = met * 58.15                         # metabolic rate [W/m2]
    mw = m - wme * 58.15                    # internal heat production [W/m2]
    fcl = np.where(icl <= 0.078, 1.0 + 1.29 * icl, 1.05 + 0.645 * icl)
    hcf = 12.1 * np.sqrt(vel)               # forced convection coefficient
    taa, tra = ta + 273.0, tr + 273.0
    tcla = taa + (35.5 - ta) / (3.5 * icl + 0.1)
    p1 = icl * fcl
    p2, p3, p4 = p1 * 3.96, p1 * 100.0, p1 * taa
    p5 = 308.7 - 0.028 * mw + p2 * (tra / 100.0) ** 4
    xn, xf = tcla / 100.0, tcla / 50.0
    hc = np.zeros_like(ta)
    active = finite.copy()
    # Clothing surface temperature by the Annex D fixed-point iteration, per element.
    for _ in range(_MAX_ITERATIONS):
        xf = np.where(active, (xf + xn) / 2.0, xf)
        hcn = 2.38 * np.abs(100.0 * xf - taa) ** 0.25
        hc_step = np.maximum(hcf, hcn)
        xn_step = (p5 + p4 * hc_step - p2 * xf ** 4) / (100.0 + p3 * hc_step)
        hc = np.where(active, hc_step, hc)
        xn = np.where(active, xn_step, xn)
        active &= np.abs(xn - xf) > _EPSILON
        if not active.any():
            break
    tcl = 100.0 * xn - 273.0
    hl1 = 3.05e-3 * (5733.0 - 6.99 * mw - pa)                       # diffusion through skin
    hl2 = np.where(mw > 58.15, 0.42 * (mw - 58.15), 0.0)            # sweating
    hl3 = 1.7e-5 * m * (5867.0 - pa)                                # latent respiration
    hl4 = 0.0014 * m * (34.0 - ta)                                  # dry respiration
    hl5 = 3.96 * fcl * (xn ** 4 - (tra / 100.0) ** 4)               # radiation
    hl6 = fcl * hc * (tcl - ta)                                     # convection
    ts = 0.303 * np.exp(-0.036 * m) + 0.028
    pmv = ts * (mw - hl1 - hl2 - hl3 - hl4 - hl5 - hl6)
    ppd = 100.0 - 95.0 * np.exp(-0.03353 * pmv ** 4 - 0.2179 * pmv ** 2)
    pmv = np.where(finite, pmv, np.nan)
    ppd = np.where(finite, ppd, np.nan)

    def inside(values, key):
        low, high = LIMITS[key]
        return (values >= low) & (values <= high)

    valid = (finite & inside(ta, "ta") & inside(tr, "tr") & inside(vel, "vel") & inside(met, "met")
             & inside(clo, "clo") & inside(pa, "pa") & inside(np.nan_to_num(pmv, nan=99.0), "pmv"))
    return pmv, ppd, valid
