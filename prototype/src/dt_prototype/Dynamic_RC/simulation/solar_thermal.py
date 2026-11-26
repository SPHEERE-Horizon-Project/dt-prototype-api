"""Roof-mounted solar thermal collectors for DHW (EXTENDED).

Port of ``reference_building.solar_thermal_system.SolarThermal_Collector``:
flat-plate collectors sized per the BOSCH manual rule (scaled by the site's
annual irradiation relative to Albany, NY). The produced heat offsets the
domestic hot water demand; surplus is discarded (no seasonal storage —
extension point).

Collector output (corrected 12 Nov 2026) uses the EN ISO 9806 quasi-steady
equation shared with the energy layer (:mod:`dt_prototype.common.solar_collector`):
q = max(eta0 G - a1 dT - a2 dT^2, 0) with dT = T_fluid,mean - T_out. The legacy
curve eta = 0.8 - 0.013 (T_in - T_out)/(...) lacked the 1/G normalisation of
the loss term, overestimated output at low irradiance and could exceed eta0.
Default coefficients equal the supplied energy-layer example (illustrative).
"""

from __future__ import annotations

import numpy as np

from dt_prototype.common.preprocessing.weather import WeatherData
from dt_prototype.common.solar_collector import collector_heat
from dt_prototype.Dynamic_RC.simulation.zone import Zone

# Collector coefficients (EN ISO 9806 form): optical efficiency of the retained
# reference and the loss coefficients of the supplied energy-layer example.
_ETA0 = 0.8  # optical efficiency [-]
_A1 = 3.5  # first-order heat-loss coefficient [W/(m2 K)]
_A2 = 0.015  # second-order heat-loss coefficient [W/(m2 K2)]
# BOSCH-manual sizing rule: m2 of collector per litre/day of DHW at Albany, NY
_SIZING_SLOPE = 0.0104
_ALBANY_ANNUAL_IRRADIATION = 1569.0  # [kWh/m2 year]
# nominal temperature lift used to convert DHW energy to draw volume [K]
_DHW_NOMINAL_LIFT = 33.0  # 45 °C delivery - 12 °C aqueduct
_WATER_SPECIFIC_HEAT = 4186.0  # [J/(kg K)]


class SolarThermalCollector:
    """Flat-plate solar thermal field on the roof surfaces of a zone.

    Parameters
    ----------
    zone : Zone
        Assembled zone (roof surfaces provide area and irradiance).
    weather : WeatherData
        Processed weather (annual irradiation drives the sizing).
    daily_dhw_kwh : float
        Average daily DHW energy demand [kWh/day] (sizing input).
    fluid_inlet_temperature : float
        Collector inlet (aqueduct) temperature [°C].
    fluid_max_outlet_temperature : float
        Design maximum outlet temperature [°C].
    max_coverage_factor : float
        Upper bound on the roof fraction covered by collectors (the retained reference
        default 5%).
    eta0, a1, a2 : float
        EN ISO 9806 collector coefficients [-, W/(m2 K), W/(m2 K2)]. The mean
        fluid temperature is the mean of inlet and design outlet temperature.
    """

    def __init__(
        self,
        zone: Zone,
        weather: WeatherData,
        daily_dhw_kwh: float,
        fluid_inlet_temperature: float = 12.0,
        fluid_max_outlet_temperature: float = 90.0,
        max_coverage_factor: float = 0.05,
        eta0: float = _ETA0,
        a1: float = _A1,
        a2: float = _A2,
    ) -> None:
        self.t_in = fluid_inlet_temperature
        self.t_out_max = fluid_max_outlet_temperature
        self.eta0, self.a1, self.a2 = eta0, a1, a2
        self.t_fluid_mean = 0.5 * (fluid_inlet_temperature + fluid_max_outlet_temperature)
        self._roofs = [
            s for s in zone.surfaces if s.surface_type == "Roof" and s.poa_global is not None
        ]
        total_roof = sum(r.gross_area for r in self._roofs)

        # BOSCH sizing rule (per litre/day) scaled by the site / Albany
        # irradiation ratio; DHW energy converted to draw volume at the
        # nominal temperature lift
        dt_hours = weather.timestep_seconds / 3600.0
        annual_irradiation = float(weather.df["ghi"].sum()) * dt_hours / 1000.0  # [kWh/m2]
        daily_litres = daily_dhw_kwh * 3.6e6 / (_WATER_SPECIFIC_HEAT * _DHW_NOMINAL_LIFT)
        sized_area = (
            _SIZING_SLOPE * (_ALBANY_ANNUAL_IRRADIATION / max(annual_irradiation, 1.0))
            * daily_litres
        )
        self.coverage_factor = (
            min(sized_area / total_roof, max_coverage_factor) if total_roof > 0 else 0.0
        )
        self.collector_area = self.coverage_factor * total_roof

    def production(self, t_ext: np.ndarray) -> np.ndarray:
        """Collected heat series [W] (EN ISO 9806 quasi-steady form).

        Parameters
        ----------
        t_ext : numpy.ndarray
            Outdoor air temperature [°C].

        Returns
        -------
        numpy.ndarray
            Useful collected heat [W], zero without irradiance.
        """
        total = np.zeros_like(t_ext, dtype=float)
        for roof in self._roofs:
            total += collector_heat(
                roof.poa_global, t_ext, area_m2=roof.gross_area * self.coverage_factor,
                eta0=self.eta0, a1_W_m2K=self.a1, a2_W_m2K2=self.a2,
                mean_fluid_temperature_C=self.t_fluid_mean,
            )
        return total
