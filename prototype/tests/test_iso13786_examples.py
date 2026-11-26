"""ISO 13786:2007 Annex D examples against the shared chain matrix and the Annex A estimates (WP17a check)."""
from __future__ import annotations

import math

import pytest

from dt_prototype.common.preprocessing.archetypes import ConstructionSpec, Layer
from dt_prototype.common.wall_dynamics import DAY, chain_matrix, iso13786_kappa, room_first, storage_impedance
from scripts.investigations.capacity_5r1c import kappa_annex_a, kappa_detailed

CONCRETE = Layer(thickness=0.200, conductivity=1.80, density=2400.0, specific_heat=1000.0)
# Example 2, stored outside -> inside: coating, polystyrene, concrete
EXAMPLE_2 = [Layer(0.005, 1.00, 1200.0, 1500.0), Layer(0.100, 0.04, 30.0, 1400.0), CONCRETE]


def wall(layers):
    return ConstructionSpec(name="example", construction_type="ExtWall", layers=list(layers))


def kappas(construction, films):
    matrix = chain_matrix(room_first(construction), DAY, r_room=construction.r_si if films else 0.0,
                          r_far=construction.r_se if films else 0.0)
    omega = 2 * math.pi / DAY
    return (1 / (omega * abs(storage_impedance(matrix, "room"))) / 1e3,
            1 / (omega * abs(storage_impedance(matrix, "far"))) / 1e3)


def test_example_1_surface_resistances_as_in_the_standard():
    construction = wall([CONCRETE])
    # 1/7.7 = 0.1299 and 0.04 m2K/W, the 0.13 and 0.04 of the example
    assert (construction.r_si, construction.r_se) == pytest.approx((0.13, 0.04), abs=5e-4)
    assert kappas(construction, films=False) == pytest.approx((224, 224), abs=0.5)  # Table D.1 text
    assert kappas(construction, films=True) == pytest.approx((86, 171), abs=0.5)
    assert tuple(k / 1e3 for k in iso13786_kappa(construction)) == pytest.approx((86, 171), abs=0.5)


def test_example_2_multilayer():
    assert kappas(wall(EXAMPLE_2), films=True) == pytest.approx((82, 12), abs=0.5)  # Table D.4


def test_detailed_variants_of_the_investigation_match():
    construction = wall([CONCRETE])
    assert tuple(k / 1e3 for k in kappa_detailed(construction, films=True)) == pytest.approx((86, 171), abs=0.5)
    assert tuple(k / 1e3 for k in kappa_detailed(construction, films=False)) == pytest.approx((224, 224), abs=0.5)


def test_annex_a_effective_thickness_matches_tables_d1_and_d5():
    one = wall([CONCRETE])
    assert kappa_annex_a(one, "room") / 1e3 == pytest.approx(240)
    assert kappa_annex_a(one, "far") / 1e3 == pytest.approx(240)
    assert kappa_annex_a(one, "room", surface_resistance=True) / 1e3 == pytest.approx(97, abs=0.5)
    assert kappa_annex_a(one, "far", surface_resistance=True) / 1e3 == pytest.approx(197, abs=0.5)
    two = wall(EXAMPLE_2)
    assert kappa_annex_a(two, "room") / 1e3 == pytest.approx(240)  # internal, effective thickness
    assert kappa_annex_a(two, "far") / 1e3 == pytest.approx(9)  # external, thin coating before insulation
    assert kappa_annex_a(two, "room", surface_resistance=True) / 1e3 == pytest.approx(97, abs=0.5)
