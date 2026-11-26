"""Annual sensible/latent parity across independently loaded geometry routes.

Compare each solver with itself: RC/monthly approximation differences are not
input-format errors. Per-zone comparisons prevent aggregation hiding a mismatch.
"""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dt_prototype.common.project import ProjectInputs
from dt_prototype.Energy_carriers.adapters import solve_cases

ROOT = Path(__file__).resolve().parents[1]
ROUTES = [
    ("Dynamic_RC", "5R1C", "profile"),
    ("Dynamic_RC", "7R2C", "profile"),
    ("Monthly_SS", "5R1C", "profile"),
    ("Monthly_SS", "5R1C", "monthly_mean"),
    ("Monthly_SS_simplified", "5R1C", "profile"),
    ("Monthly_SS_VBDD", "5R1C", "profile"),
]


@pytest.fixture(scope="module")
def moisture_districts():
    projects = [ProjectInputs.load(ROOT / "configs" / name)
                for name in ("example.json", "example_tabular.json")]
    # Enable the same boundary before preprocessing both source formats.
    for project in projects:
        project.configuration["operating"]["moisture"] = {"enabled": True}
    districts = [project.preprocess() for project in projects]
    assert [str(b.geometry.building_id) for b in districts[0].buildings] == [
        "1", "18", "19", "20", "21"]
    assert districts[0].building_names == districts[1].building_names
    return districts, deepcopy(projects[0].configuration["operating"])


@pytest.mark.parametrize("family,model,method", ROUTES,
                         ids=[f"{f}-{m}-{s}" for f, m, s in ROUTES])
@pytest.mark.parametrize("building_index,controlled", [
    (0, False), (1, False), (2, False), (3, False), (4, False), (0, True)
], ids=["building-1", "building-18", "building-19", "building-20", "building-21",
        "scheduled-humidification"])
def test_sensible_and_latent_input_parity(
    moisture_districts, tmp_path, family, model, method, building_index, controlled
):
    districts, operating = moisture_districts
    operating = deepcopy(operating)
    operating["moisture"]["method"] = method
    results = []
    for route, district in zip(("geojson", "tabular"), districts):
        building, weather = district.buildings[building_index], district.weather
        if controlled:
            # Original cases exercise summer extraction. A separate dry case
            # ensures humidification and independent operating hours are active,
            # without changing the original five case-study inputs.
            building, weather = deepcopy(building), deepcopy(weather)
            weather.df["specific_humidity"] = .0001
            for zone in building.zones:
                zone.schedule.humidity_setpoint_low[:] = .4
                zone.schedule.humidity_setpoint_high[:] = .6
                zone.schedule.internal_gain_latent[:] = 0.
                zone.schedule.humidity_operation = np.asarray(
                    (weather.df.index.dayofweek < 5)
                    & (weather.df.index.hour >= 8) & (weather.df.index.hour < 18), float)
        results.append(solve_cases(
            building, weather, operating, family, tmp_path / route,
            dynamic_options=dict(model=model, latent=True, plants=False, pv_battery=False),
            zone_mode="sum"))

    assert len(results[0]) == len(results[1]) == 1
    expected, actual = results[0][0], results[1][0]
    assert expected.zones.keys() == actual.zones.keys()
    for label in expected.zones:
        pd.testing.assert_frame_equal(actual.zones[label], expected.zones[label], check_exact=True)
    expected, actual = expected.total(), actual.total()
    pd.testing.assert_frame_equal(actual, expected, check_exact=True)
    energy = [c for c in actual if c.endswith("_kWh")]
    assert np.isfinite(actual[energy].to_numpy()).all()
    assert (actual[energy].to_numpy() >= 0).all()
    assert actual.period_id.nunique() == 12
    latent = "humidification_kWh" if controlled else "dehumidification_kWh"
    assert actual[latent].sum() > 0, "Parity must exercise a nonzero latent load"

    if family == "Dynamic_RC":
        # Also check hourly temperatures, RH and gross AHU coils before energy
        # conversion; equal annual totals alone could hide compensating errors.
        pd.testing.assert_frame_equal(
            pd.read_csv(tmp_path / "tabular" / "thermal_dynamic.csv"),
            pd.read_csv(tmp_path / "geojson" / "thermal_dynamic.csv"), check_exact=True)
