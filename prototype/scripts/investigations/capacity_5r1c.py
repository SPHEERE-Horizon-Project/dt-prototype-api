"""WP17a: heat capacity of the 5R1C network — check against ISO 13786/13790 and sensitivity.

Not imported by the package. Every variant replaces the 5R1C capacity only inside this
process, through the capacity function (``iso13790_capacity_kappa``) or the parameter step
of the two 5R1C model classes (Dynamic_RC and Monthly_SS); the package runs unmodified.
Since WP17b (15 November 2026) the package default is C0nf; every variant below is set
explicitly, so the labels keep their WP17a meaning. Variants:

=========  ===================================================================================
C0         code of 0.6.0 (and of the WP17a run): ISO 13786 detailed method, 24 h, surface
           resistances R_si and R_se included, IntFloor read from its far (ceiling) face
C0n        the same detailed method without surface resistances: ISO 13790 clause G.7 (the
           procedures ignore the surface-resistance correction) and ISO 13786 (omit the
           boundary layers where they are taken into account separately; the 5R1C network
           carries them as H_ms = 9.1 A_m)
C0f, C0nf  C0 and C0n with the IntFloor capacity taken from its room (floor) face instead of
           the far face, so that each slab inside a zone counts both faces once (ISO 13786
           Annex A: a component inside the zone counts both surfaces); no effect without IntFloor.
           C0nf is the package default since WP17b
C1         ISO 13786 Annex A effective-thickness method, maximum 0.10 m (ISO 13790 Table 11,
           1 day), no surface-resistance correction (G.7)
C1s        C1 with the Annex A.3 surface-resistance correction (for comparison with C0)
C2_<class> ISO 13790 Table 12 default class: C_m = c x A_f, A_m = a x A_f
x<f>       sensitivity: C0 capacity C_m multiplied by f, A_m unchanged
=========  ===================================================================================

Except in C0f and C0nf, every surface uses the face of the 0.6.0 code (room face; far face
for IntFloor), so those variants differ only in the areal capacity. Outputs (to --output): capacities,
the BESTEST matrix per variant (scripts/bestest/run_cases.run_case, two passes) and the
annual demand of the five example buildings (Dynamic_RC 5R1C and Monthly_SS).

    PYTHONPATH=src python scripts/investigations/capacity_5r1c.py --weather <DRYCOLDTMY.epw> --output <new dir>
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout
import io
import json
import math
from pathlib import Path
import sys
import time

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
for entry in (str(ROOT / "src"), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from dt_prototype.common.wall_dynamics import (DAY, chain_matrix, room_first, storage_impedance,  # noqa: E402
                                               vdi6007_surface_params)

ANNEX_A_MAX_THICKNESS_M = 0.10  # ISO 13790 Table 11 (period 1 d); ISO 13786 Table A.1 (1 day)
INSULATION_CONDUCTIVITY = 0.10  # W/(m K): a layer at or below this is "thermal insulation" (reading)
TABLE_12 = {"very_light": (80e3, 2.5), "light": (110e3, 2.5), "medium": (165e3, 2.5), "heavy": (260e3, 3.0),
            "very_heavy": (370e3, 3.5)}
SCALES = (0.5, 1.5, 2.0, 3.0)
KAPPA_VARIANTS = ("C0", "C0n", "C0f", "C0nf", "C1", "C1s")


# --------------------------------------------------------------------------------------------- #
# Areal heat capacities
# --------------------------------------------------------------------------------------------- #
def kappa_detailed(construction, films: bool = True, period_s: float = DAY) -> tuple[float, float]:
    """ISO 13786 clause 7 kappa_1, kappa_2 [J/(m2 K)], with or without the surface resistances."""
    matrix = chain_matrix(room_first(construction), period_s, r_room=construction.r_si if films else 0.0,
                          r_far=construction.r_se if films else 0.0)
    omega = 2.0 * math.pi / period_s
    return (float(1.0 / (omega * abs(storage_impedance(matrix, "room")))),
            float(1.0 / (omega * abs(storage_impedance(matrix, "far")))))


def kappa_annex_a(construction, face: str = "room", surface_resistance: bool = False,
                  max_thickness: float = ANNEX_A_MAX_THICKNESS_M) -> float:
    """ISO 13786 Annex A.2.4 effective thickness (and A.3 surface resistance) [J/(m2 K)].

    d_T = min(half the total thickness, thickness up to the first insulating layer, maximum);
    kappa = sum(rho c d) over d_T; with A.3, kappa' = kappa / sqrt(1 + (omega kappa R_s)^2).
    """
    layers = room_first(construction)
    if face == "far":
        layers = list(reversed(layers))
    total = sum(layer.thickness for layer in layers)
    to_insulation = 0.0
    for layer in layers:
        if layer.conductivity <= INSULATION_CONDUCTIVITY:
            break
        to_insulation += layer.thickness
    depth = min(total / 2.0, to_insulation, max_thickness)
    kappa, used = 0.0, 0.0
    for layer in layers:
        if used >= depth:
            break
        part = min(layer.thickness, depth - used)
        kappa += layer.density * layer.specific_heat * part
        used += part
    if surface_resistance:
        resistance = construction.r_si if face == "room" else construction.r_se
        omega = 2.0 * math.pi / DAY
        kappa = kappa / math.sqrt(1.0 + (omega * kappa * resistance) ** 2)
    return float(kappa)


def _face(construction) -> int:
    """Face read by the 0.6.0 code: far (index 1) for IntFloor, room (index 0) otherwise."""
    return 1 if construction.construction_type == "IntFloor" else 0


def kappa_function(variant: str):
    """(construction) -> kappa [J/(m2 K)], the signature of ``iso13790_capacity_kappa``.

    C2_<class> and x<f> start from C0 and change C_m (and A_m) afterwards (``_override``).
    """
    if variant in ("C0", "C0n") or variant.startswith(("C2_", "x")):
        films = variant != "C0n"
        return lambda c: kappa_detailed(c, films=films)[_face(c)]
    if variant in ("C0f", "C0nf"):
        films = variant == "C0f"
        return lambda c: kappa_detailed(c, films=films)[0]   # room face of every surface
    if variant in ("C1", "C1s"):
        resistance = variant == "C1s"
        return lambda c: kappa_annex_a(c, "far" if _face(c) else "room", resistance)
    raise ValueError(f"unknown variant {variant!r}")


def variants() -> list[str]:
    return [*KAPPA_VARIANTS, *(f"C2_{name}" for name in TABLE_12), *(f"x{f:g}" for f in SCALES)]


# --------------------------------------------------------------------------------------------- #
# Swapping the capacity inside this process
# --------------------------------------------------------------------------------------------- #
@contextmanager
def capacity_variant(variant: str):
    import dt_prototype.Dynamic_RC.simulation.models.model_5r1c as dynamic
    import dt_prototype.Monthly_SS.simulation.models.model_5r1c as monthly
    saved = [(dynamic, "iso13790_capacity_kappa", dynamic.iso13790_capacity_kappa),
             (monthly, "iso13790_capacity_kappa", monthly.iso13790_capacity_kappa)]
    classes = [cls for cls in vars(dynamic).values() if isinstance(cls, type) and hasattr(cls, "_compute_parameters")
               and cls.__module__ == dynamic.__name__] + \
              [cls for cls in vars(monthly).values() if isinstance(cls, type) and hasattr(cls, "_compute_parameters")
               and cls.__module__ == monthly.__name__]
    saved += [(cls, "_compute_parameters", cls.__dict__["_compute_parameters"]) for cls in classes]
    try:
        function = kappa_function(variant)
        dynamic.iso13790_capacity_kappa = function
        monthly.iso13790_capacity_kappa = function
        if variant.startswith(("C2_", "x")):
            for cls in classes:
                module = dynamic if cls.__module__ == dynamic.__name__ else monthly
                cls._compute_parameters = _override(cls.__dict__["_compute_parameters"], variant, module)
        yield
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)


def _override(original, variant: str, module):
    def compute(self):
        original(self)
        if variant.startswith("C2_"):
            per_area, ratio = TABLE_12[variant[3:]]
            area = float(self.zone.net_floor_area)
            self.Cm, self.Am = per_area * area, ratio * area
        else:
            self.Cm = self.Cm * float(variant[1:])
        self.Htr_ms = self.Am * module._H_TR_MS
        if hasattr(self, "Htr_em"):
            self.Htr_em = 1.0 / (1.0 / self.Htr_op - 1.0 / self.Htr_ms)
    return compute


# --------------------------------------------------------------------------------------------- #
# Capacities of the zones
# --------------------------------------------------------------------------------------------- #
def zone_capacities(project_json: Path, label: str) -> pd.DataFrame:
    from dt_prototype.common.project import ProjectInputs
    import dt_prototype.Dynamic_RC.simulation.runner  # noqa: F401  (registers the networks)
    from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig
    from dt_prototype.Dynamic_RC.simulation.model_base import get_model_class
    project = ProjectInputs.load(project_json)
    district = project.preprocess()
    operation = {k: tuple(v) if k.endswith("_season") else v for k, v in project.configuration["operating"].items()}
    config = SimulationConfig(**operation, **dict(project.configuration["dynamic"], model="5R1C"))
    rows = []
    for building in district.buildings:
        for index, zone in enumerate(building.zones):
            for variant in variants():
                with capacity_variant(variant):
                    model = get_model_class("5R1C")(building, district.weather, config, zone_index=index)
                area = float(model.zone.net_floor_area)
                rows.append(dict(source=label, building_id=str(building.geometry.building_id),
                                 zone_id=str(zone.geometry.zone_label), variant=variant, floor_area_m2=area,
                                 Cm_MJ_K=model.Cm / 1e6, Cm_kJ_K_m2=model.Cm / 1e3 / area, Am_m2=model.Am,
                                 Am_over_floor_area=model.Am / area,
                                 tau_transmission_h=model.Cm / 3600.0 / model.UA_tot))
            model = get_model_class("5R1C")(building, district.weather, config, zone_index=index)
            c_vdi = sum(vdi6007_surface_params(s.construction, s.opaque_area, asim=s.is_external)[1]
                        for s in model.zone.surfaces)
            rows.append(dict(source=label, building_id=str(building.geometry.building_id),
                             zone_id=str(zone.geometry.zone_label), variant="7R2C_VDI6007",
                             floor_area_m2=float(model.zone.net_floor_area), Cm_MJ_K=c_vdi / 1e6,
                             Cm_kJ_K_m2=c_vdi / 1e3 / float(model.zone.net_floor_area)))
    return pd.DataFrame(rows)


def construction_kappas(project_json: Path, label: str) -> pd.DataFrame:
    """Room-face areal capacity of every construction in use, by method, period and films."""
    from dt_prototype.common.project import ProjectInputs
    import dt_prototype.Dynamic_RC.simulation.runner  # noqa: F401
    from dt_prototype.Dynamic_RC.simulation.config import SimulationConfig
    from dt_prototype.Dynamic_RC.simulation.model_base import get_model_class
    project = ProjectInputs.load(project_json)
    district = project.preprocess()
    config = SimulationConfig(model="5R1C", latent=False)
    seen, rows = set(), []
    for building in district.buildings:
        model = get_model_class("5R1C")(building, district.weather, config, zone_index=0)
        for surface in model.zone.surfaces:
            c = surface.construction
            key = (c.name, c.construction_type)
            if key in seen:
                continue
            seen.add(key)
            face = 1 if surface.surface_type == "IntFloor" else 0
            area = 1.0
            rows.append(dict(source=label, construction=c.name, type=c.construction_type,
                             steady_kJ_m2K=sum(l.density * l.specific_heat * l.thickness for l in c.layers) / 1e3,
                             iso_24h_films=kappa_detailed(c, True)[face] / 1e3,
                             iso_24h_no_films=kappa_detailed(c, False)[face] / 1e3,
                             iso_7d_no_films=kappa_detailed(c, False, 7 * DAY)[face] / 1e3,
                             annex_a=kappa_annex_a(c, "far" if face else "room") / 1e3,
                             annex_a_films=kappa_annex_a(c, "far" if face else "room", True) / 1e3,
                             vdi6007_C1=vdi6007_surface_params(c, area, asim=surface.is_external)[1] / 1e3))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------------- #
# Simulations
# --------------------------------------------------------------------------------------------- #
def bestest(weather: Path, out: Path, steps_variants: dict) -> pd.DataFrame:
    from scripts.bestest.build_cases import load_cases
    from scripts.bestest.run_cases import run_case
    rows = []
    for steps, names in steps_variants.items():
        for variant in names:
            tick = time.time()
            with capacity_variant(variant), redirect_stdout(io.StringIO()):
                for case_id in load_cases():
                    rows += run_case(case_id, "S1", "5R1C", steps, weather,
                                     out / "bestest" / f"{variant}_{steps}" / case_id, variant=variant)
            print(f"BESTEST {variant}, {steps} step(s)/h: {time.time() - tick:.0f} s", flush=True)
    return pd.DataFrame(rows)


def examples(out: Path) -> pd.DataFrame:
    from dt_prototype.Energy_carriers.workflow import run_project
    from dt_prototype.Monthly_SS_VBDD import VBOptions
    project, energy = ROOT / "configs" / "example.json", ROOT / "configs" / "energy_example.json"
    rows = []
    runs = [(v, "Dynamic_RC", "5R1C") for v in variants()] + [(v, "Monthly_SS", None) for v in variants()]
    runs.append(("7R2C_reference", "Dynamic_RC", "7R2C"))
    for variant, engine, model in runs:
        folder = out / "examples" / f"{engine}_{model or ''}_{variant}"
        context = capacity_variant(variant) if variant != "7R2C_reference" else capacity_variant("C0")
        with context, redirect_stdout(io.StringIO()):
            run_project(project, energy, folder, engine=engine, model=model, zone_mode="sum", vb_solar="direct",
                        vb_options=VBOptions(), diagnostics="core", progress=lambda *a, **k: None)
        annual = pd.read_csv(folder / "energy_annual.csv", dtype={"building_id": str})
        annual = annual[annual.representation == "sum_of_independent_zones"] if (
            annual.representation == "sum_of_independent_zones").any() else annual
        for building, part in annual.groupby("building_id"):
            rows.append(dict(variant=variant, engine=engine, model=model or "", building_id=building,
                             zone_heating_kWh=float(part.zone_heating_kWh.sum()),
                             zone_cooling_kWh=float(part.zone_cooling_kWh.sum())))
    return pd.DataFrame(rows)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--weather", type=Path, required=True, help="DRYCOLD weather file (BESTEST)")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    out = args.output.resolve()
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite {out}")
    out.mkdir(parents=True)
    from scripts.bestest.build_cases import build_case
    bestest_projects = {}
    for case_id in ("600", "900"):
        bestest_projects[case_id] = build_case(case_id, "S1", "5R1C", 1, args.weather.resolve(),
                                               out / "bestest_inputs" / case_id)
    capacity = pd.concat([zone_capacities(path, f"BESTEST {case_id}") for case_id, path in bestest_projects.items()]
                         + [zone_capacities(ROOT / "configs" / "example.json", "example")], ignore_index=True)
    capacity.to_csv(out / "capacities.csv", index=False)
    kappas = pd.concat([construction_kappas(path, f"BESTEST {case_id}") for case_id, path in bestest_projects.items()]
                       + [construction_kappas(ROOT / "configs" / "example.json", "example")], ignore_index=True)
    kappas.to_csv(out / "construction_kappas.csv", index=False)
    print("capacities written", flush=True)
    results = bestest(args.weather.resolve(), out, {1: variants(), 4: ["C0", "C0n", "C1", "C1s"]})
    results.to_csv(out / "bestest_results.csv", index=False)
    example = examples(out)
    example.to_csv(out / "example_annual.csv", index=False)
    (out / "settings.json").write_text(json.dumps(dict(
        variants=variants(), table_12=TABLE_12, scales=SCALES, annex_a_max_thickness_m=ANNEX_A_MAX_THICKNESS_M,
        insulation_conductivity_W_mK=INSULATION_CONDUCTIVITY, weather=str(args.weather.resolve())), indent=2) + "\n",
        encoding="utf-8")
    print(f"done: {out}")


if __name__ == "__main__":
    main()
