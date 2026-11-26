"""Scale overrides of library inputs (WP-C2): pure functions, no file access, inputs never mutated.

Used by ``preparation.prepare_setup`` for the study overrides

- ``opaque_u_scale``: external wall, roof and ground floor air-to-air U x s;
- ``window_u_scale``: window U x s;
- ``electric_gains_scale``: appliances and lighting profiles x s;
- ``dhw_scale``: DHW draw-off profile x s;
- ``heating_generation_scale``: generation efficiency or COP x s of the heating technologies;
- ``ventilation_flow_scale``: mechanical ventilation profile x s;
- ``ahu_heat_recovery_eff``: sensible heat-recovery efficiency of the AHU (absolute).

Opaque U of a layered construction (decision D4 of the WP-C1/C2 plan): one conductivity
factor for every layer, solved so that the air-to-air U is exactly s x U. With the film
resistance R_f = R_si + R_se of the construction type and the layer resistance R_net,

    R_net,new = 1 / (s * U_raw) - R_f,    U_raw = 1 / (R_net + R_f)

(U_raw is the value before the GroundFloor factor 0.7, which multiplies both sides), and every
conductivity is multiplied by R_net / R_net,new. Thickness, density and specific heat are kept,
so the areal heat capacity is unchanged while the room-face capacity of ISO 13786 (and the
7R2C R1/C1) follows the new conductivities, as it physically would.
"""
from __future__ import annotations

from copy import deepcopy
import math

from dt_prototype.common.constants import SURFACE_HEAT_TRANSFER_COEF

OPAQUE_ELEMENTS = {"ext_wall": "ExtWall", "roof": "Roof", "ground_floor": "GroundFloor"}
DAY_KEYS = ("weekday", "weekend", "saturday", "sunday")
SCALE_LIMITS = (0.0, 10.0)            # 0 < s <= 10 (decision D7)
RECOVERY_LIMITS = (0.0, 0.95)          # 0 <= eta <= 0.95


def check_scale(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not SCALE_LIMITS[0] < value <= SCALE_LIMITS[1]:
        raise ValueError(f"Invalid {label}: {value!r} (a factor 0 < s <= 10)")
    return float(value)


def check_recovery(value, label: str = "ahu_heat_recovery_eff") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not RECOVERY_LIMITS[0] <= value <= RECOVERY_LIMITS[1]:
        raise ValueError(f"Invalid {label}: {value!r} (0 <= efficiency <= 0.95)")
    return float(value)


def film_resistance(construction_type: str) -> float:
    coefficients = SURFACE_HEAT_TRANSFER_COEF[construction_type]
    return 1.0 / coefficients["inside"] + 1.0 / coefficients["outside"]


def scale_construction_u(element: dict, construction_type: str, s: float, label: str = "element") -> dict:
    """An envelope element with its air-to-air U multiplied by ``s`` (both element forms).

    ``s == 1`` returns an unchanged copy (no rounding of the conductivities).
    """
    out = deepcopy(element)
    if s == 1.0:
        return out
    if "layers" in out:
        layers = out["layers"]
        r_net = sum(layer["thickness"] / layer["conductivity"] for layer in layers)
        r_f = film_resistance(construction_type)
        u_raw = 1.0 / (r_net + r_f)
        r_new = 1.0 / (s * u_raw) - r_f
        if r_new <= 0.0:
            limit = 1.0 / (u_raw * r_f)
            raise ValueError(f"opaque_u_scale {s!r} is not physical for {label}: the films alone allow at most "
                             f"s = {limit:.6g}")
        factor = r_net / r_new
        for layer in layers:
            layer["conductivity"] = layer["conductivity"] * factor
    if "u_value" in out:
        u_new = out["u_value"] * s
        if 1.0 / u_new - film_resistance(construction_type) <= 0.0 and "layers" not in out:
            limit = 1.0 / (out["u_value"] * film_resistance(construction_type))
            raise ValueError(f"opaque_u_scale {s!r} is not physical for {label}: at most s = {limit:.6g}")
        out["u_value"] = u_new
    return out


def scale_profile(profile, s: float):
    """A schedule profile (scalar, weekday/weekend pair or weekday/saturday/sunday triple) x ``s``.

    Fields other than the day profiles (for example ``radiant_fraction``) are left unchanged.
    """
    if isinstance(profile, bool):
        raise ValueError("a profile cannot be boolean")
    if s == 1.0:
        return deepcopy(profile)
    if isinstance(profile, (int, float)):
        return float(profile) * s
    if isinstance(profile, list):
        return [float(value) * s for value in profile]
    if isinstance(profile, dict):
        out = deepcopy(profile)
        for key in DAY_KEYS:
            if key in out:
                out[key] = scale_profile(out[key], s)
        return out
    raise ValueError(f"unsupported profile {profile!r}")


def scale_end_use(entry: dict, *, electric_gains=None, dhw=None, ventilation=None, recovery=None) -> dict:
    """One end-use schedule entry with the end-use overrides applied (``None`` = not applied)."""
    out = deepcopy(entry)
    if electric_gains is not None:
        for key in ("appliances", "lighting"):
            if key in out:
                out[key] = scale_profile(out[key], electric_gains)
    if dhw is not None and "dhw" in out:
        block = out["dhw"]
        if isinstance(block, dict) and "flow_l_per_m2_h" in block:
            block["flow_l_per_m2_h"] = scale_profile(block["flow_l_per_m2_h"], dhw)
        else:
            out["dhw"] = scale_profile(block, dhw)
    if ventilation is not None:
        for key in ("ventilation_flow_per_area", "ventilation_ach"):
            if key in out and out[key] is not None:
                out[key] = scale_profile(out[key], ventilation)
    if recovery is not None and isinstance(out.get("ahu"), dict):
        out["ahu"]["sensible_recovery_eff"] = recovery
    return out


def scale_performance(performance: dict, s: float) -> dict:
    """A technology performance curve with every coefficient x ``s`` (efficiency or COP x s)."""
    out = deepcopy(performance)
    if s != 1.0:
        out["coefficients"] = [float(c) * s for c in out["coefficients"]]
    return out
