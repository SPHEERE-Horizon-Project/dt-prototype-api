"""Roof-mounted photovoltaic production and battery storage (EXTENDED).

Simplified migration of ``reference_building.pv_system.PV_system``: the same
installed-capacity assumptions (400 W modules of 1.7 m2, default 45% roof
coverage) with the pvlib ADR efficiency model replaced by the standard
NOCT cell-temperature model with a linear temperature coefficient.

EXTENDED: the :class:`Battery` model is migrated from the retained reference
``PV_system.Battery`` / ``Battery_charge`` — same performance parameters and
capacity-sizing rule (80th percentile of the rolling one-day deficit).
Dispatch was corrected on 12 Nov 2026: charge/discharge efficiencies now apply
only to energy that actually enters or leaves storage, and the state of charge
is updated within the same time step, so the PV-side and load-side meter
balances close exactly (docs/review_20261112.md).
"""

from __future__ import annotations

import numpy as np

from dt_prototype.Dynamic_RC.simulation.zone import Zone

# Installed capacity assumptions (as in the retained reference)
_MODULE_POWER_STC = 400.0  # [W]
_MODULE_AREA = 1.7  # [m2]
_G_STC = 1000.0  # [W/m2]
# NOCT temperature model parameters
_NOCT = 45.0  # [°C]
_TEMP_COEFF = -0.004  # [1/K] relative power per K above 25 °C


class PVSystem:
    """PV array on the roof surfaces of a zone.

    Parameters
    ----------
    zone : Zone
        Assembled zone (roof surfaces provide area and irradiance).
    coverage_factor : float
        Fraction of the roof area covered by modules (the retained reference default 0.45).
    """

    def __init__(self, zone: Zone, coverage_factor: float = 0.45) -> None:
        self.coverage_factor = coverage_factor
        self._roofs = [
            s for s in zone.surfaces if s.surface_type == "Roof" and s.poa_global is not None
        ]

    def production(self, t_ext: np.ndarray) -> np.ndarray:
        """Electric production series [W].

        Parameters
        ----------
        t_ext : numpy.ndarray
            Outdoor air temperature [°C].

        Returns
        -------
        numpy.ndarray
            AC production [W] (inverter losses folded into the temperature
            derating; simplified).
        """
        total = np.zeros_like(t_ext, dtype=float)
        for roof in self._roofs:
            poa = roof.poa_global
            p_stc = roof.gross_area * self.coverage_factor / _MODULE_AREA * _MODULE_POWER_STC
            t_cell = t_ext + (_NOCT - 20.0) / 800.0 * poa
            eta_rel = 1.0 + _TEMP_COEFF * (t_cell - 25.0)
            total += p_stc * (poa / _G_STC) * np.clip(eta_rel, 0.0, None)
        return total


class Battery:
    """PV battery storage (port of the retained reference ``PV_system.Battery_charge``).

    Performance parameters are the retained reference's defaults; the usable capacity is
    sized from the 80th percentile of the rolling one-day electricity
    deficit (production minus load), as in the original.

    Parameters
    ----------
    charge_efficiency, discharge_efficiency : float
        Round-trip split efficiencies [-].
    max_charge, min_charge : float
        Usable state-of-charge window [0-1].
    initial_charge : float
        Initial state of charge [0-1].
    solar_save_days : int
        Length of the sizing window [days] (the retained reference ``days_of_solar_save``).
    """

    def __init__(
        self,
        charge_efficiency: float = 0.98,
        discharge_efficiency: float = 0.98,
        max_charge: float = 0.95,
        min_charge: float = 0.2,
        initial_charge: float = 0.6,
        solar_save_days: int = 1,
    ) -> None:
        self.charge_efficiency = charge_efficiency
        self.discharge_efficiency = discharge_efficiency
        self.max_charge = max_charge
        self.min_charge = min_charge
        self.initial_charge = initial_charge
        self.solar_save_days = solar_save_days
        self.capacity_wh: float = 0.0  # set by size()

    def size(self, pv: np.ndarray, load: np.ndarray, dt_hours: float) -> float:
        """Size the capacity [Wh] as the retained reference: 80th percentile of the rolling
        one-day minimum cumulative (load - production) energy balance.

        Parameters
        ----------
        pv, load : numpy.ndarray
            Production and electric load series [W].
        dt_hours : float
            Time step [h].

        Returns
        -------
        float
            Sized capacity [Wh] (0 when PV never exceeds the load).
        """
        window = max(1, int(round(self.solar_save_days * 24.0 / dt_hours)))
        deficit_wh = (load - pv) * dt_hours  # [Wh] per step
        n = len(deficit_wh)
        padded = np.concatenate([deficit_wh, np.zeros(window - 1)])
        cumsum = np.cumsum(np.concatenate([[0.0], padded]))
        # rolling window cumulative sums: shape (n, window)
        windows = np.lib.stride_tricks.sliding_window_view(cumsum, window + 1)[:n]
        rolling_min = (windows[:, 1:] - windows[:, [0]]).min(axis=1)
        rolling_min = np.clip(rolling_min, None, 0.0)
        self.capacity_wh = float(np.quantile(-rolling_min, 0.8))
        return self.capacity_wh

    def dispatch(
        self, pv: np.ndarray, load: np.ndarray, dt_hours: float
    ) -> dict[str, np.ndarray]:
        """Simulate the battery over the year with exact energy accounting.

        Each step: PV first serves the load directly; a surplus charges the
        battery up to the usable window (charging losses on the stored energy
        only) and the rest is exported; a deficit is met from storage down to
        the minimum state of charge (discharging losses on the drawn energy
        only) and the rest is imported. Balances, per step and in [W]:

            pv   = direct_solar + to_battery + to_grid
            load = direct_solar + from_battery + from_grid
            losses = to_battery - stored + drawn - from_battery

        Parameters
        ----------
        pv, load : numpy.ndarray
            Production and electric load series [W].
        dt_hours : float
            Time step [h].

        Returns
        -------
        dict of numpy.ndarray
            ``soc`` [0-1] at the end of each step, and power series [W]:
            ``to_battery`` (PV sent to storage, before charging losses),
            ``from_battery`` (power delivered to the load, after discharging
            losses), ``to_grid``, ``from_grid``, ``direct_solar`` and
            ``losses`` (conversion losses).
        """
        if self.capacity_wh == 0.0:
            self.size(pv, load, dt_hours)

        pv = np.asarray(pv, dtype=float)
        load = np.asarray(load, dtype=float)
        n = len(pv)
        max_wh = self.max_charge * self.capacity_wh
        min_wh = self.min_charge * self.capacity_wh
        direct_wh = np.minimum(pv, load) * dt_hours
        surplus_wh = np.clip(pv - load, 0.0, None) * dt_hours
        deficit_wh = np.clip(load - pv, 0.0, None) * dt_hours

        level = self.initial_charge * self.capacity_wh
        state = np.zeros(n)
        to_battery = np.zeros(n)
        from_battery = np.zeros(n)
        losses = np.zeros(n)
        for i in range(n):
            if surplus_wh[i] > 0.0:
                stored = min(surplus_wh[i] * self.charge_efficiency, max(max_wh - level, 0.0))
                to_battery[i] = stored / self.charge_efficiency
                losses[i] += to_battery[i] - stored
                level += stored
            elif deficit_wh[i] > 0.0:
                drawn = min(deficit_wh[i] / self.discharge_efficiency, max(level - min_wh, 0.0))
                from_battery[i] = drawn * self.discharge_efficiency
                losses[i] += drawn - from_battery[i]
                level -= drawn
            state[i] = level

        to_grid = surplus_wh - to_battery
        from_grid = deficit_wh - from_battery
        soc = state / self.capacity_wh if self.capacity_wh > 0 else state
        return {
            "soc": soc,
            "to_battery": to_battery / dt_hours,
            "from_battery": from_battery / dt_hours,
            "to_grid": to_grid / dt_hours,
            "from_grid": from_grid / dt_hours,
            "direct_solar": direct_wh / dt_hours,
            "losses": losses / dt_hours,
        }
