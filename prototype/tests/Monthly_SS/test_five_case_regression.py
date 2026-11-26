from pathlib import Path

import pytest

from dt_prototype.common.preprocessing.building_input import preprocess_district
from dt_prototype.Monthly_SS.run import annual_summary, run_portfolio


DATA = Path(__file__).resolve().parents[2] / "data" / "examples"

# MWh annual total sensible (zone + AHU) heating/cooling of the five example buildings.
# Updated 12 Nov 2026 for the physics corrections of docs/physics_corrections_20261112.md
# (ISO 13786 films on the correct faces; air-to-air U_c in opaque solar/sky terms).
# Values before the correction, from the prior QSS-vs-dynamic validation (v0.5.1):
#   1: (320.081, 72.104)  2: (138.054, 34.289)  3: (304.314, 37.863)
#   4: (1159.575, 84.637) 5: (2931.188, 269.089)
# Updated 15 Nov 2026 for the 5R1C heat-capacity correction (WP17b, owner's decision:
# C_m without surface films, ISO 13790 G.7; both faces of internal slabs, ISO 13786
# Annex A; reports/wp17b_5r1c_capacity_20261115). Values of 12 Nov 2026 (v0.6.0):
#   1: (326.465, 73.678)  2: (140.956, 34.755)  3: (307.849, 38.739)
#   4: (1161.358, 83.912) 5: (2936.090, 267.270)
EXPECTED_MWH = {
    "Test building 1": (318.268, 67.969),
    "Test building 2": (137.298, 32.435),
    "Test building 3": (303.527, 35.088),
    "Test building 4": (1156.115, 71.225),
    "Test building 5": (2920.843, 231.122),
}


def test_five_case_annual_qss_regression() -> None:
    district = preprocess_district(
        DATA / "example_district.geojson",
        DATA / "ITA_Venezia-Tessera.161050_IGDG.epw",
        DATA / "archetypes.json",
        DATA / "schedules.json",
    )
    summary = annual_summary(run_portfolio(district)) / 1000.0
    assert set(summary.index) == set(EXPECTED_MWH)
    for building, (heating, cooling) in EXPECTED_MWH.items():
        assert summary.loc[building, "total_sensible_heating_demand_kWh"] == pytest.approx(heating, abs=0.002)
        assert summary.loc[building, "total_sensible_cooling_demand_kWh"] == pytest.approx(cooling, abs=0.002)
