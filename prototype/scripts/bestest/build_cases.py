"""Build ANSI/ASHRAE Standard 140-2007 (BESTEST) inputs for the Dynamic_RC solvers.

No solver code is changed or patched. Every case is expressed through the existing
project JSON, tabular geometry, envelope, schedule and system-template inputs.
Where the software cannot take a specified value directly, an equivalent input is
derived from the data of the Standard (Section 5.1.5, "Equivalent Modeling
Methods") and every intermediate step is written to ``equivalence_steps.json``.

Input sets (decided before any case was run; see data/bestest/deviation_register.csv):

S0  minimum equivalence: window-to-wall ratio and facade assignment, altitude-adjusted
    air flows (Tables 2 and 10), adiabatic floor, fully convective system template.
S1  S0 plus equivalences taken from tables of the Standard: glazing angular dependence
    (Table 7) as seasonal window coefficients, equivalent wall solar absorptance for
    the facade assignment, and insulation thickness matching the air-to-air resistance
    obtained with the Standard's surface coefficients (Tables 1, 4, 5, 17, 18).

Units: m, m2, m3, W/(m K), kg/m3, J/(kg K), W/(m2 K), degrees Celsius, 1/h.
Layers are stored inside -> outside in the specification (as in the Standard) and
written outside -> inside, which is the storage convention of the envelope library.
"""
from __future__ import annotations

import argparse
import csv
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:  # source checkout without installation
    sys.path.insert(0, str(ROOT / "src"))

from dt_prototype.common.constants import SURFACE_HEAT_TRANSFER_COEF  # noqa: E402
from dt_prototype.common.preprocessing.weather import process_epw  # noqa: E402
from dt_prototype.Dynamic_RC.simulation import zone as _zone_module  # noqa: E402

DATA = ROOT / "data" / "bestest"
INPUT_SETS = ("S0", "S1")
MODELS = ("5R1C", "7R2C")
CALENDAR_YEAR = 2023          # non-leap; schedules are identical on every day
AZIMUTH_SUBDIVISIONS = 8      # 45 degree bins: N, E, S, W fall on bin centres
SUMMER_MONTHS = [4, 5, 6, 7, 8, 9]   # equinox to equinox, for the seasonal glazing factors
OFF_LOW_C, OFF_HIGH_C = -99.0, 99.0  # set-points that can never be reached = equipment off
# Software constants that the equivalences refer to (read only, never modified).
SOFTWARE_DIFFUSE_SHGC_FACTOR = float(_zone_module._SHGC_DIFFUSE_FACTOR)


def load_spec() -> dict:
    return json.loads((DATA / "specification.json").read_text(encoding="utf-8"))


def load_cases() -> dict[str, dict]:
    with (DATA / "cases.csv").open(encoding="utf-8", newline="") as stream:
        return {row["case_id"]: row for row in csv.DictReader(stream)}


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@lru_cache(maxsize=4)
def hourly_weather(weather_epw: str):
    """Hourly weather processed exactly as the solvers will receive it."""
    return process_epw(weather_epw, year=CALENDAR_YEAR, time_steps_per_hour=1,
                       azimuth_subdivisions=AZIMUTH_SUBDIVISIONS)


# --------------------------------------------------------------------------- #
# Glazing optics from Table 7
# --------------------------------------------------------------------------- #
def shgc_at_cosine(cos_theta, spec: dict) -> np.ndarray:
    """SHGC at incidence angle theta, interpolated on cos(theta) (Section 5.2.1.11)."""
    table = spec["window"]["angular_shgc"]
    cosines = np.cos(np.radians(table["angle_deg"]))[::-1]      # ascending
    values = np.asarray(table["shgc"], dtype=float)[::-1]
    return np.interp(np.clip(cos_theta, 0.0, 1.0), cosines, values)


def hemispherical_shgc(spec: dict) -> float:
    """Isotropic-diffuse SHGC: integral of SHGC(mu) 2 mu dmu over mu = cos(theta) in [0, 1]."""
    mu = np.linspace(0.0, 1.0, 20001)
    integrand = shgc_at_cosine(mu, spec) * 2.0 * mu
    return float(np.sum((integrand[1:] + integrand[:-1]) / 2.0) * (mu[1] - mu[0]))


# --------------------------------------------------------------------------- #
# Equivalences
# --------------------------------------------------------------------------- #
def facade_assignment(case: dict, spec: dict) -> dict:
    """Window-to-wall ratio and model wall surfaces.

    The software applies one ratio to every external wall. The ratio that gives the
    specified glazed area is (window area) / (total external wall area). To keep the
    glazing on the specified orientation(s), all external wall area is assigned to
    those orientations in proportion to their window area. Total opaque wall area,
    total glazed area and glazing orientation are then exact; only the orientation
    of the opaque wall area differs from the specification (deviation D02).
    """
    geometry = spec["geometry"]
    walls = geometry["wall_area_m2"]
    windows = geometry["window_area_m2"][case["windows"]]
    total_wall = sum(walls.values())
    total_window = sum(windows.values())
    if total_window == 0.0:
        surfaces = [dict(orientation=o, area_m2=a, azimuth_deg=geometry["azimuth_deg"][o])
                    for o, a in walls.items()]
        wwr = 0.0
    else:
        wwr = total_window / total_wall
        surfaces = [dict(orientation=o, area_m2=total_wall * w / total_window,
                         azimuth_deg=geometry["azimuth_deg"][o]) for o, w in windows.items()]
    for surface in surfaces:
        surface["glazed_area_m2"] = surface["area_m2"] * wwr
        surface["opaque_area_m2"] = surface["area_m2"] * (1.0 - wwr)
    return dict(
        total_external_wall_area_m2=total_wall, specified_window_area_m2=windows,
        total_window_area_m2=total_window, window_to_wall_ratio=wwr, model_wall_surfaces=surfaces,
        specified_opaque_wall_area_m2={o: walls[o] - windows.get(o, 0.0) for o in walls},
        check_total_glazed_area_m2=sum(s["glazed_area_m2"] for s in surfaces),
        check_total_opaque_area_m2=sum(s["opaque_area_m2"] for s in surfaces))


def facade_irradiation(spec: dict, weather) -> dict:
    """Annual plane-of-array global irradiation on the four facades [kWh/m2]."""
    result = {}
    for orientation, azimuth in spec["geometry"]["azimuth_deg"].items():
        column, _ = weather.irradiance_columns(azimuth, 90.0)
        result[orientation] = float(weather.df[column].sum() / 1000.0)
    return result


def equivalent_absorptance(facade: dict, spec: dict, weather, absorptance: float) -> dict:
    """Wall absorptance conserving the annual solar energy absorbed by the opaque walls."""
    irradiation = facade_irradiation(spec, weather)
    specified = sum(area * irradiation[o] for o, area in facade["specified_opaque_wall_area_m2"].items())
    model = sum(s["opaque_area_m2"] * irradiation[s["orientation"]] for s in facade["model_wall_surfaces"])
    return dict(annual_irradiation_kWh_m2=irradiation,
                specified_incident_on_opaque_walls_kWh=specified,
                model_incident_on_opaque_walls_kWh=model,
                specified_absorptance=absorptance,
                equivalent_absorptance=absorptance * specified / model)


def glazing_seasonal_factors(facade: dict, spec: dict, weather) -> dict:
    """Seasonal window coefficients reproducing the Table 7 transmitted solar energy.

    Software model:  Q = SHGC_n A f (I_dir + c_dif I_dif), c_dif fixed in the solver.
    Table 7 model:   Q = A (SHGC(theta) I_dir + SHGC_hem I_dif).
    f for a season is the ratio of the two sums over that season, area weighted over
    the glazed orientations. Irradiance and sun position are those the solver uses.
    """
    frame = weather.df
    elevation = np.radians(frame["sun_elevation"].to_numpy())
    sun_azimuth = np.radians(frame["sun_azimuth"].to_numpy())
    shgc_normal = spec["window"]["shgc_normal"]
    shgc_hemispherical = hemispherical_shgc(spec)
    summer = np.isin(frame.index.month, SUMMER_MONTHS)
    sums = {season: dict(table7=0.0, software=0.0) for season in ("summer", "winter")}
    for surface in facade["model_wall_surfaces"]:
        if surface["glazed_area_m2"] <= 0.0:
            continue
        glob_col, dir_col = weather.irradiance_columns(surface["azimuth_deg"], 90.0)
        direct = frame[dir_col].to_numpy()
        diffuse = frame[glob_col].to_numpy() - direct
        cos_theta = np.cos(elevation) * np.cos(sun_azimuth - math.radians(surface["azimuth_deg"]))
        table7 = shgc_at_cosine(cos_theta, spec) * direct + shgc_hemispherical * diffuse
        software = shgc_normal * (direct + SOFTWARE_DIFFUSE_SHGC_FACTOR * diffuse)
        for season, mask in (("summer", summer), ("winter", ~summer)):
            sums[season]["table7"] += surface["glazed_area_m2"] * float(table7[mask].sum()) / 1000.0
            sums[season]["software"] += surface["glazed_area_m2"] * float(software[mask].sum()) / 1000.0
    factors = {season: values["table7"] / values["software"] for season, values in sums.items()}
    if not all(0.0 < value <= 1.0 for value in factors.values()):
        raise ValueError(f"Seasonal glazing factors outside (0, 1]: {factors}")
    return dict(summer_months=SUMMER_MONTHS, shgc_normal=shgc_normal,
                shgc_hemispherical_from_table7=shgc_hemispherical,
                software_diffuse_factor=SOFTWARE_DIFFUSE_SHGC_FACTOR,
                transmitted_kWh=sums, shading_coef_summer=factors["summer"],
                shading_coef_winter=factors["winter"])


def construction_layers(key: str, software_type: str, case: dict, spec: dict, input_set: str) -> tuple[list, dict]:
    """Layers inside -> outside and the steps of the surface-coefficient equivalence.

    S1: the insulation thickness is changed so that the air-to-air resistance with the
    software's fixed surface coefficients equals the resistance obtained with the
    Standard's coefficients. The insulation layers carry negligible heat capacity, so
    the dynamic behaviour is unaffected.
    """
    layers = [dict(layer) for layer in spec["constructions_inside_to_outside"][key]]
    coefficients = spec["surface_coefficients_W_m2K"][
        "emittance_0.1" if case["radiative"] == "case_195" else "emittance_0.9"]
    films = SURFACE_HEAT_TRANSFER_COEF[software_type]
    layer_r = sum(l["thickness"] / l["conductivity"] for l in layers)
    r_standard = 1.0 / coefficients["interior"] + layer_r + 1.0 / coefficients["exterior_opaque"]
    r_software = 1.0 / films["inside"] + layer_r + 1.0 / films["outside"]
    steps = dict(construction=key, software_type=software_type,
                 standard_interior_W_m2K=coefficients["interior"],
                 standard_exterior_W_m2K=coefficients["exterior_opaque"],
                 software_interior_W_m2K=films["inside"], software_exterior_W_m2K=films["outside"],
                 layer_resistance_m2K_W=layer_r, air_to_air_R_standard_m2K_W=r_standard,
                 air_to_air_R_software_specified_layers_m2K_W=r_software,
                 U_standard_W_m2K=1.0 / r_standard, U_software_specified_layers_W_m2K=1.0 / r_software,
                 adjusted=False)
    if input_set == "S1":
        insulation = next(l for l in layers if l.get("insulation"))
        specified = insulation["thickness"]
        insulation["thickness"] = specified + insulation["conductivity"] * (r_standard - r_software)
        if insulation["thickness"] <= 0.0:
            raise ValueError(f"{key}: equivalent insulation thickness is not positive")
        steps.update(adjusted=True, insulation_material=insulation["material"],
                     insulation_thickness_specified_m=specified,
                     insulation_thickness_equivalent_m=insulation["thickness"],
                     air_to_air_R_software_equivalent_m2K_W=r_standard)
    return layers, steps


def _library_layers(layers: list) -> list:
    """Inside -> outside (Standard) to outside -> inside (envelope library)."""
    return [dict(thickness=l["thickness"], conductivity=l["conductivity"],
                 density=l["density"], specific_heat=l["specific_heat"]) for l in reversed(layers)]


# --------------------------------------------------------------------------- #
# Schedules
# --------------------------------------------------------------------------- #
def _profile(values: list[float]) -> dict:
    return {"weekday": values, "weekend": values}


def schedule(case: dict, spec: dict) -> tuple[dict, dict]:
    controls, flows, geometry = spec["controls"], spec["air_flows"], spec["geometry"]
    control = case["control"]
    hours = range(24)
    if control == "deadband":
        heating, cooling = controls["deadband"]["heating_setpoint_C"], controls["deadband"]["cooling_setpoint_C"]
    elif control == "setback":
        c = controls["setback"]
        heating = _profile([c["setback_setpoint_C"] if h in c["setback_hours_0_based"] else c["heating_setpoint_C"]
                            for h in hours])
        cooling = c["cooling_setpoint_C"]
    elif control == "night_vent":
        c = controls["night_vent"]
        heating = OFF_LOW_C
        cooling = _profile([c["cooling_setpoint_C"] if h in c["cooling_on_hours_0_based"] else OFF_HIGH_C
                            for h in hours])
    elif control == "bang_bang_20":
        heating, cooling = controls["bang_bang_20"]["heating_setpoint_C"], controls["bang_bang_20"]["cooling_setpoint_C"]
    elif control == "free_float":
        heating, cooling = OFF_LOW_C, OFF_HIGH_C
    else:
        raise ValueError(f"Unknown control {control}")
    vent_ach = flows["vent_fan_m3_h_sea_level_program"] / geometry["volume_m3"]
    ventilation = (_profile([vent_ach if h in flows["vent_fan_on_hours_0_based"] else 0.0 for h in hours])
                   if case["night_vent"] == "yes" else 0.0)
    end_use = {"heating_setpoint": heating, "cooling_setpoint": cooling, "ventilation_ach": ventilation}
    gains = spec["internal_gains"]
    intensity = gains["power_W"] / geometry["floor_area_m2"] if case["internal_gains"] == "yes" else 0.0
    if intensity > 0.0:
        end_use["appliances"] = {**_profile([intensity] * 24), "radiant_fraction": gains["radiative_fraction"]}
    steps = dict(internal_gain_W_m2=intensity, vent_fan_ach=vent_ach if case["night_vent"] == "yes" else 0.0,
                 vent_fan_m3_h_input=flows["vent_fan_m3_h_sea_level_program"] if case["night_vent"] == "yes" else 0.0,
                 off_setpoints_C=[OFF_LOW_C, OFF_HIGH_C])
    return end_use, steps


# --------------------------------------------------------------------------- #
# Case assembly
# --------------------------------------------------------------------------- #
def build_case(case_id: str, input_set: str, model: str, steps_per_hour: int, weather_epw: str | Path,
               out_dir: str | Path, *, initial_temperature: float = 20.0, floor: str = "adiabatic",
               convective_system: bool = True) -> Path:
    """Write one runnable case folder and return the project JSON path.

    ``floor`` and ``convective_system`` exist only for the documented sensitivity
    runs: ``floor="outdoor_air"`` keeps the software's default ground-floor boundary
    and ``convective_system=False`` uses the default ideal load (65 % convective).
    """
    if input_set not in INPUT_SETS or model not in MODELS:
        raise ValueError("input_set must be S0 or S1 and model 5R1C or 7R2C")
    if floor not in ("adiabatic", "outdoor_air"):
        raise ValueError("floor must be adiabatic or outdoor_air")
    spec, case = load_spec(), load_cases()[case_id]
    weather_epw = Path(weather_epw).resolve()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)
    (out / "geometry").mkdir()
    weather = hourly_weather(str(weather_epw))
    geometry, flows = spec["geometry"], spec["air_flows"]
    free_float = case["control"] == "free_float"

    facade = facade_assignment(case, spec)
    radiative = spec["opaque_radiative"]["case_195" if case["radiative"] == "case_195" else "standard"]
    absorptance = radiative["solar_absorptance_exterior"]
    series = spec["mass_series"][case["mass"]]
    wall_layers, wall_steps = construction_layers(series["wall"], "ExtWall", case, spec, input_set)
    roof_layers, roof_steps = construction_layers(series["roof"], "Roof", case, spec, input_set)
    floor_layers = [dict(layer) for layer in spec["constructions_inside_to_outside"][series["floor"]]]

    window = dict(u_value=spec["window"]["u_value_W_m2K"], shgc=spec["window"]["shgc_normal"],
                  frame_factor=spec["window"]["frame_fraction"], shading_coef=1.0)
    steps = dict(schema_version="1.0", case_id=case_id, input_set=input_set, model=model,
                 steps_per_hour=steps_per_hour, standard_section=case["source"],
                 weather_file=weather_epw.name, weather_sha256=sha256(weather_epw),
                 facade=facade, surface_coefficients=dict(wall=wall_steps, roof=roof_steps),
                 floor=dict(boundary=floor, note="Adiabatic: Section 5.2.1.5 decouples the floor from the ground; "
                            "the 7R2C network also needs one internal-mass surface (deviation D06)."))
    wall_absorptance = absorptance
    if input_set == "S1" and facade["total_window_area_m2"] > 0.0:
        absorptance_steps = equivalent_absorptance(facade, spec, weather, absorptance)
        wall_absorptance = absorptance_steps["equivalent_absorptance"]
        glazing_steps = glazing_seasonal_factors(facade, spec, weather)
        window.update(shading_coef_summer=glazing_steps["shading_coef_summer"],
                      shading_coef_winter=glazing_steps["shading_coef_winter"],
                      summer_months=SUMMER_MONTHS)
        steps.update(wall_absorptance=absorptance_steps, glazing=glazing_steps)
    infiltration = flows["infiltration_ach_sea_level_program"] if case["infiltration"] == "yes" else 0.0
    steps["infiltration"] = dict(specified_ach=flows["infiltration_ach_specified"] if case["infiltration"] == "yes" else 0.0,
                                 input_ach=infiltration, altitude_factor=flows["altitude_factor"],
                                 source="Table 2, programs with fixed sea-level assumption")

    envelope = {"envelopes": {"bestest": {
        "ext_wall": {"layers": _library_layers(wall_layers), "absorptance": wall_absorptance},
        "roof": {"layers": _library_layers(roof_layers), "absorptance": absorptance},
        "ground_floor": {"layers": _library_layers(floor_layers), "absorptance": absorptance},
        # Required by the library reader; the test building has no surfaces of these types.
        "int_wall": {"layers": _library_layers(wall_layers), "absorptance": absorptance},
        "int_ceiling": {"layers": _library_layers(roof_layers), "absorptance": absorptance},
        "window": window, "wwr": facade["window_to_wall_ratio"], "infiltration_ach": infiltration}}}
    end_use, schedule_steps = schedule(case, spec)
    steps["schedule"] = schedule_steps
    system = spec["mechanical_system"]
    systems = {
        "heating_systems": {"bestest_ideal": {
            "description": "Standard 140 Section 5.2.1.13: 100 % convective, 100 % efficient",
            "convective_fraction": system["convective_fraction"], "emission_efficiency": 1.0,
            "distribution_efficiency": 1.0, "regulation_efficiency": 1.0, "generation_efficiency": 1.0,
            "fuel": "electric"}},
        "cooling_systems": {"bestest_ideal": {
            "description": "Standard 140 Section 5.2.1.13: 100 % convective, 100 % efficient",
            "convective_fraction": system["convective_fraction"], "emission_efficiency": 1.0,
            "distribution_efficiency": 1.0, "regulation_efficiency": 1.0, "eer": 1.0, "fuel": "electric"}}}

    with (out / "geometry" / "buildings.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["building_id", "building_name", "envelope", "heating_system", "cooling_system",
                         "solar_technologies", "n_floors", "height_m", "footprint_area_m2"])
        writer.writerow(["bestest", f"BESTEST {case_id}", "bestest", "bestest_ideal", "bestest_ideal", "",
                         1, geometry["height_m"], geometry["floor_area_m2"]])
    with (out / "geometry" / "zones.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["building_id", "zone_id", "zone_name", "end_use", "n_floors", "net_floor_area_m2", "volume_m3"])
        writer.writerow(["bestest", "zone", f"BESTEST {case_id} zone", "bestest", 1,
                         geometry["floor_area_m2"], geometry["volume_m3"]])
    with (out / "geometry" / "surfaces.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["building_id", "zone_id", "surface_index", "surface_type", "area_m2", "azimuth_deg",
                         "tilt_deg", "boundary_condition"])
        rows = [("ExtWall", s["area_m2"], s["azimuth_deg"], 90.0, "auto") for s in facade["model_wall_surfaces"]]
        rows.append(("Roof", geometry["floor_area_m2"], 0.0, 0.0, "auto"))
        rows.append(("GroundFloor", geometry["floor_area_m2"], 0.0, 0.0, "adiabatic" if floor == "adiabatic" else "auto"))
        for index, (kind, area, azimuth, tilt, boundary) in enumerate(rows):
            writer.writerow(["bestest", "zone", index, kind, repr(float(area)), azimuth, tilt, boundary])

    if free_float:
        dynamic = dict(plants=False, heating_max_power=0.0, cooling_max_power=0.0)
    elif convective_system:
        dynamic = dict(plants=True, heating_max_power=system["heating_capacity_W"],
                       cooling_max_power=-system["cooling_capacity_W"])
    else:
        dynamic = dict(plants=False, heating_max_power=None, cooling_max_power=None)
    steps["mechanical_system"] = dict(free_float=free_float, convective_template=convective_system and not free_float,
                                      **dynamic)
    project = {
        "schema_version": "1.0",
        "description": f"ASHRAE 140-2007 BESTEST case {case_id}, input set {input_set}, {model}, "
                       f"{steps_per_hour} step(s) per hour. Generated by scripts/bestest/build_cases.py.",
        "inputs": {"geometry": "geometry", "geometry_format": "tabular", "weather_epw": str(weather_epw),
                   "envelopes": "envelopes.json", "schedules": "schedules.json", "systems": "systems.json",
                   "calendar_year": CALENDAR_YEAR, "time_steps_per_hour": steps_per_hour,
                   "azimuth_subdivisions": AZIMUTH_SUBDIVISIONS},
        "operating": {"heating_season": [1, 365], "cooling_season": [1, 365], "ahu_mode": "extended",
                      "initial_temperature": float(initial_temperature), "initial_specific_humidity": 0.005},
        "dynamic": {"model": model, "latent": False, "sizing": "static", "dhw_tank": False,
                    "pv_battery": False, **dynamic},
        "simplified": {"comparison_mode": "seasonal_ahu", "zone_mode": "sum"},
    }
    steps["initial_temperature_C"] = float(initial_temperature)
    for name, content in (("envelopes.json", envelope), ("schedules.json", {"end_uses": {"bestest": end_use}}),
                          ("systems.json", systems), ("project.json", project), ("equivalence_steps.json", steps)):
        (out / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return out / "project.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--weather", type=Path, required=True, help="DRYCOLD weather file in EPW format")
    parser.add_argument("--output", type=Path, required=True, help="New directory for the case folders")
    parser.add_argument("--cases", nargs="*", default=None)
    parser.add_argument("--input-sets", nargs="*", default=list(INPUT_SETS), choices=INPUT_SETS)
    parser.add_argument("--models", nargs="*", default=list(MODELS), choices=MODELS)
    parser.add_argument("--steps-per-hour", type=int, default=1)
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=False)
    for case_id in args.cases or list(load_cases()):
        for input_set in args.input_sets:
            for model in args.models:
                path = build_case(case_id, input_set, model, args.steps_per_hour, args.weather,
                                  args.output / f"{case_id}_{input_set}_{model}_{args.steps_per_hour}")
                print(path)


if __name__ == "__main__":
    main()
