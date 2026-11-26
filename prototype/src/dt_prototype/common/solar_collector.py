"""Quasi-steady solar collector heat output shared by all solar-thermal paths.

EN ISO 9806 quasi-steady efficiency form, written as a power balance per
collector area so that it is well defined at zero irradiance::

    q = max(eta0 G - a1 dT - a2 dT^2, 0)            [W/m2]
    dT = max(T_fluid,mean - T_out, 0)               [K]

Equivalent to eta = eta0 - a1 dT/G - a2 dT^2/G for G > 0; the efficiency can
never exceed eta0 and the output is zero without irradiance. The heat-loss
lift is not allowed to become a gain when the outdoor air is warmer than the
fluid (conservative, as in the shared energy layer).

Used by ``Energy_carriers.preprocessing`` (shared energy layer) and by the
native ``Dynamic_RC`` collector (corrected 12 Nov 2026; it previously used a
legacy linear curve without the 1/G normalisation of the loss term).
"""
from __future__ import annotations

import numpy as np


def collector_heat(
    irradiance_W_m2: np.ndarray,
    outdoor_temp_C: np.ndarray,
    *,
    area_m2: float,
    eta0: float,
    a1_W_m2K: float,
    a2_W_m2K2: float,
    mean_fluid_temperature_C: float,
) -> np.ndarray:
    """Collector heat output [W] at the collector outlet (no storage).

    Parameters
    ----------
    irradiance_W_m2 : numpy.ndarray
        Plane-of-array global irradiance [W/m2]; negative values are treated as 0.
    outdoor_temp_C : numpy.ndarray
        Outdoor air temperature [degC].
    area_m2 : float
        Collector aperture/gross area used with the coefficients [m2].
    eta0, a1_W_m2K, a2_W_m2K2 : float
        Optical efficiency and first/second-order heat-loss coefficients.
    mean_fluid_temperature_C : float
        Mean collector fluid temperature [degC].
    """
    g = np.maximum(np.asarray(irradiance_W_m2, dtype=float), 0)
    lift = np.maximum(mean_fluid_temperature_C - np.asarray(outdoor_temp_C, dtype=float), 0)
    return area_m2 * np.maximum(eta0 * g - a1_W_m2K * lift - a2_W_m2K2 * lift**2, 0)
