"""Compile a concise single-run setup into the existing physical input contracts.

No thermal algorithms, tariffs, equipment sizing or assessment factors are inferred.
All generated inputs are private snapshots; source datasets are never edited.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import shutil

from .common import input_scaling
from .common.json_io import load_json
from .common.preprocessing.geometry import building_geometry_from_feature, load_district_geojson, ring_area
from .common.preprocessing.tabular_geometry import load_district_tables, write_district_tables

BUILDING_FIELDS = {"building_id", "name", "footprint_area_m2", "aspect_ratio", "n_floors",
    "storey_height_m", "orientation_deg", "zone_count", "end_use", "lower_end_use",
    "middle_end_use", "upper_end_use", "envelope", "heating_system", "cooling_system",
    "solar_technologies", "net_floor_coeff", "shape", "wing_width_fraction", "wing_depth_fraction"}
SHAPE_FIELDS = {"shape", "wing_width_fraction", "wing_depth_fraction"}
DIMENSIONS = {"footprint_area_m2", "aspect_ratio", "n_floors", "storey_height_m",
              "orientation_deg", "net_floor_coeff"} | SHAPE_FIELDS
OVERRIDES = {"geometry_format", "geometry", "weather_epw", "calendar_year", "time_steps_per_hour",
    "envelope", "end_use", "lower_end_use", "middle_end_use", "upper_end_use", "zone_count",
    "heating_system", "cooling_system", "wwr", "infiltration_ach", "heating_setpoint_C",
    "cooling_setpoint_C", "pv_roof_fraction", "solar_thermal_roof_fraction", "energy_config",
    "opaque_u_scale", "window_u_scale", "electric_gains_scale", "dhw_scale", "heating_generation_scale",
    "ventilation_flow_scale", "ahu_heat_recovery_eff"} | DIMENSIONS
# Scale overrides (WP-C2, common/input_scaling.py): factors 0 < s <= 10; the heat recovery is absolute.
SCALE_OVERRIDES = ("opaque_u_scale", "window_u_scale", "electric_gains_scale", "dhw_scale",
                   "heating_generation_scale", "ventilation_flow_scale")


def strict_keys(data, allowed, label):
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError(f"{label}: expected object with fields {sorted(allowed)}")


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def hash_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def number(value, label, low=0, high=None, integer=False):
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or value < low or (high is not None and value > high)
            or (integer and type(value) is not int)):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def load_setup(path):
    path = Path(path).resolve()
    data = load_json(path)
    strict_keys(data, {"schema_version", "description", "project_config", "energy_config",
                      "building", "geometry_format", "pipeline_template"}, "setup")
    if data.get("schema_version") != "1.0" or not data.get("project_config"):
        raise ValueError("setup requires schema_version 1.0 and project_config")
    for key in ("project_config", "energy_config", "pipeline_template"):
        if key in data:
            if not isinstance(data[key], str) or not data[key].strip():
                raise ValueError(f"setup.{key} must be a nonempty path")
            data[key] = str((path.parent / data[key]).resolve())
    if data.get("pipeline_template") and not data.get("energy_config"):
        raise ValueError("pipeline_template requires an explicit energy_config")
    return data


def _footprint_template(building):
    """Closed unit-box rings: exterior CCW, courtyard hole CW.

    Width/depth fractions size vertical/horizontal wings in the unrotated
    bounding box. Positive strict bounds keep every footprint connected and
    every cut-out open, with no crossing or zero-length edges.
    """
    shape = building.get("shape", "rectangle")
    if not isinstance(shape, str) or shape.lower() not in {"rectangle", "l", "h", "t", "u", "courtyard"}:
        raise ValueError("shape must be rectangle, L, H, T, U or courtyard")
    shape = shape.lower()
    if shape == "rectangle":
        if (SHAPE_FIELDS - {"shape"}) & set(building):
            raise ValueError("Rectangle geometry does not accept wing fractions")
        return [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]
    x = number(building.get("wing_width_fraction", 0.25), "wing_width_fraction", low=0)
    y = number(building.get("wing_depth_fraction", 0.25), "wing_depth_fraction", low=0)
    xmax = 1 if shape in {"l", "t"} else 0.5
    ymax = 0.5 if shape == "courtyard" else 1
    if not 0 < x < xmax or not 0 < y < ymax:
        raise ValueError(f"{shape}: require 0 < wing_width_fraction < {xmax} and "
                         f"0 < wing_depth_fraction < {ymax}")
    if shape == "l":
        ring = [[0, 0], [1, 0], [1, y], [x, y], [x, 1], [0, 1], [0, 0]]
    elif shape == "t":
        left, right = (1-x)/2, (1+x)/2
        ring = [[left, 0], [right, 0], [right, 1-y], [1, 1-y],
                [1, 1], [0, 1], [0, 1-y], [left, 1-y], [left, 0]]
    elif shape == "u":
        ring = [[0, 0], [1, 0], [1, 1], [1-x, 1], [1-x, y],
                [x, y], [x, 1], [0, 1], [0, 0]]
    elif shape == "h":
        bottom, top = (1-y)/2, (1+y)/2
        ring = [[0, 0], [x, 0], [x, bottom], [1-x, bottom], [1-x, 0],
                [1, 0], [1, 1], [1-x, 1], [1-x, top], [x, top],
                [x, 1], [0, 1], [0, 0]]
    else:
        return [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]],
                [[x, y], [x, 1-y], [1-x, 1-y], [1-x, y], [x, y]]]
    return [ring]


def parametric_feature(building):
    """Generate a constant-floor-plate Polygon in projected metres.

    footprint_area_m2 excludes cut-outs/holes; aspect_ratio describes the
    unrotated bounding box, not a replacement rectangular thermal envelope.
    Both output formats are compiled from exactly this feature.
    """
    strict_keys(building, BUILDING_FIELDS, "building")
    required = {"building_id", "footprint_area_m2", "n_floors", "storey_height_m", "end_use", "envelope"}
    if required - set(building):
        raise ValueError(f"building: missing {sorted(required - set(building))}")
    b = dict(building)
    area = number(b["footprint_area_m2"], "footprint area", low=1e-12)
    ratio = number(b.get("aspect_ratio", 1), "aspect ratio", low=1e-12)
    floors = number(b["n_floors"], "n_floors", low=1, integer=True)
    height = number(b["storey_height_m"], "storey height", low=1e-12) * floors
    rotation = math.radians(number(b.get("orientation_deg", 0), "orientation", low=-360, high=360))
    for key in ("building_id", "end_use", "envelope"):
        if not isinstance(b[key], str) or not b[key].strip():
            raise ValueError(f"building.{key} must be nonempty text")
    rings = _footprint_template(b)
    fraction = sum(ring_area(ring) for ring in rings)
    if not math.isfinite(fraction) or fraction <= 0:
        raise ValueError("Shape proportions produce a degenerate footprint")
    outer_area = area / fraction
    length, width = math.sqrt(outer_area * ratio), math.sqrt(outer_area / ratio)
    shape = b.get("shape", "rectangle").lower()
    if shape != "rectangle":
        x, y = b.get("wing_width_fraction", .25), b.get("wing_depth_fraction", .25)
        gaps = [x*length, y*width,
                (1-x)*length/2 if shape == "t" else (1-(2 if shape in {"h", "u", "courtyard"} else 1)*x)*length,
                (1-2*y)*width if shape == "courtyard" else (1-y)*width/(2 if shape == "h" else 1)]
        if min(gaps) < 1e-6:
            raise ValueError("Generated footprint wings and openings must be at least 1e-6 metres")
    rings = [[[x * length * math.cos(rotation) - y * width * math.sin(rotation),
               x * length * math.sin(rotation) + y * width * math.cos(rotation)]
              for x, y in ring] for ring in rings]
    if any(not math.isfinite(v) for ring in rings for p in ring for v in p):
        raise ValueError("Footprint dimensions must produce finite coordinates")
    if shape != "rectangle" and any(
            math.dist(a, c) < 1e-6 for ring in rings for a, c in zip(ring, ring[1:])):
        raise ValueError("Generated footprint edges must be at least 1e-6 metres")
    props = {"id": b["building_id"], "Name": b.get("name", b["building_id"]),
        "Floors": floors, "Height": height, "End Use": b["end_use"], "Envelope": b["envelope"],
        "Heating System": b.get("heating_system", "IdealLoad"),
        "Cooling System": b.get("cooling_system", "IdealLoad"),
        "Solar technologies": b.get("solar_technologies", ""), "Zone Count": b.get("zone_count", 1),
        "NetFloorCoeff": b.get("net_floor_coeff", 1)}
    for key, prop in [("lower_end_use", "Lower End Use"), ("middle_end_use", "Middle End Use"),
                      ("upper_end_use", "Upper End Use")]:
        if key in b:
            props[prop] = b[key]
    return {"type": "Feature", "properties": props, "geometry": {"type": "Polygon", "coordinates": rings}}


def rectangle_feature(building):
    """Backward-compatible rectangle helper; production uses parametric_feature."""
    shape = building.get("shape", "rectangle")
    if not isinstance(shape, str) or shape.lower() != "rectangle":
        raise ValueError("rectangle_feature only accepts rectangle geometry")
    return parametric_feature(building)


def source_project(setup, overrides):
    strict_keys(overrides, OVERRIDES, "overrides")
    path = Path(setup["project_config"])
    config = load_json(path)
    # Rebase every existing path before placing a config in another directory.
    for key in ("geometry", "weather_epw", "envelopes", "schedules", "systems"):
        config["inputs"][key] = str((path.parent / config["inputs"][key]).resolve())
    if config.get("shading", {}).get("factors_file"):
        config["shading"]["factors_file"] = str((path.parent / config["shading"]["factors_file"]).resolve())
    for key in ("weather_epw", "geometry", "calendar_year", "time_steps_per_hour"):
        if key in overrides:
            config["inputs"][key] = overrides[key]
    return config


def dependencies(setup, overrides=None):
    """Content hashes used by the sequential runner before deciding to resume."""
    overrides = overrides or {}
    config = source_project(setup, overrides)
    paths = [setup["project_config"]]
    paths += [config["inputs"][k] for k in ("weather_epw", "envelopes", "schedules", "systems")]
    if "building" not in setup:
        paths.append(config["inputs"]["geometry"])
    if config.get("shading", {}).get("factors_file"):
        paths.append(config["shading"]["factors_file"])
    energy = overrides.get("energy_config", setup.get("energy_config"))
    if energy:
        paths.append(energy)
    if setup.get("pipeline_template"):
        template = Path(setup["pipeline_template"])
        paths.append(template)
        data = load_json(template)
        if data.get("mode", "forward") != "forward" or data.get("analysis", {}).get("enabled", False):
            raise ValueError("prepared studies support forward pipelines without inverse analysis; use the inverse runner separately")
        for key in ("asset_results", "resolved_quantities"):
            if data.get("assessment", {}).get("enabled") and data["assessment"].get(key):
                paths.append(template.parent / data["assessment"][key])
        if data.get("energy", {}).get("mode", "run") != "run":
            raise ValueError("prepared studies run new energy calculations; pipeline reuse is a separate command")
    files = []
    for p in paths:
        p = Path(p).resolve()
        if not p.exists():
            raise FileNotFoundError(p)
        files.extend(sorted(p.rglob("*")) if p.is_dir() else [p])
    return {str(p): hash_file(p) for p in files if p.is_file()}


def prepare_setup(setup, output, overrides=None):
    """Snapshot a resolved setup, preserving original geometry and library files."""
    if not isinstance(setup, dict):
        setup = load_setup(setup)
    overrides = overrides or {}
    scales = {key: input_scaling.check_scale(overrides[key], key) for key in SCALE_OVERRIDES if key in overrides}
    if "ahu_heat_recovery_eff" in overrides:
        scales["ahu_heat_recovery_eff"] = input_scaling.check_recovery(overrides["ahu_heat_recovery_eff"])
    end_use_scales = {name: scales[key] for name, key in (
        ("electric_gains", "electric_gains_scale"), ("dhw", "dhw_scale"), ("ventilation", "ventilation_flow_scale"),
        ("recovery", "ahu_heat_recovery_eff")) if key in scales}
    if "heating_generation_scale" in scales and not overrides.get("energy_config", setup.get("energy_config")):
        raise ValueError("heating_generation_scale needs an energy_config")
    provenance = dependencies(setup, overrides)
    if DIMENSIONS & set(overrides) and "building" not in setup:
        raise ValueError("Dimension overrides require a parametric building recipe")
    config = source_project(setup, overrides)
    out = Path(output).resolve()
    out.mkdir(parents=True, exist_ok=False)
    folder = out / "sources"
    folder.mkdir()
    for key in ("weather_epw", "envelopes", "schedules", "systems"):
        source = Path(config["inputs"][key])
        dest = folder / (key + source.suffix)
        shutil.copyfile(source, dest)
        config["inputs"][key] = str(dest)
    if config.get("shading", {}).get("factors_file"):
        dest = folder / "shading_factors.csv"
        shutil.copyfile(config["shading"]["factors_file"], dest)
        config["shading"]["factors_file"] = str(dest)
    geometry_format = overrides.get("geometry_format", setup.get("geometry_format", config["inputs"].get("geometry_format", "geojson")))
    if geometry_format not in ("geojson", "tabular"):
        raise ValueError("geometry_format must be geojson or tabular")
    mapping = {"envelope": "Envelope", "end_use": "End Use", "lower_end_use": "Lower End Use",
               "middle_end_use": "Middle End Use", "upper_end_use": "Upper End Use", "zone_count": "Zone Count",
               "heating_system": "Heating System", "cooling_system": "Cooling System"}
    if "building" in setup or Path(config["inputs"]["geometry"]).is_file():
        building = {**setup.get("building", {}), **{k: overrides[k] for k in DIMENSIONS if k in overrides}}
        collection = ({"type": "FeatureCollection", "features": [parametric_feature(building)]}
                      if "building" in setup else load_json(config["inputs"]["geometry"]))
        for feature in collection["features"]:
            for key, prop in mapping.items():
                if key in overrides:
                    feature["properties"][prop] = overrides[key]
        write_json(folder / "source_geometry.geojson", collection)
        geometries = [building_geometry_from_feature(f) for f in collection["features"]]
        if geometry_format == "geojson":
            geo = out / "geometry.geojson"
            write_json(geo, collection)
        else:
            geo = out / "geometry"
            write_district_tables(geometries, geo)
    else:
        if geometry_format == "geojson":
            raise ValueError("Tabular inputs contain no footprint coordinates; GeoJSON cannot be reconstructed")
        if any(k in overrides for k in ("zone_count", "lower_end_use", "middle_end_use", "upper_end_use")):
            raise ValueError("Repartitioning tabular floor groups requires parametric or original GeoJSON geometry")
        geometries = load_district_tables(config["inputs"]["geometry"])
        for g in geometries:
            for key in ("envelope", "heating_system", "cooling_system"):
                if key in overrides:
                    setattr(g, key, overrides[key])
            if "end_use" in overrides:
                for zone in g.zones:
                    zone.end_use = overrides["end_use"]
        geo = out / "geometry"
        write_district_tables(geometries, geo)
    config["inputs"].update(geometry=str(geo), geometry_format=geometry_format)
    envelopes = load_json(config["inputs"]["envelopes"])
    records = envelopes.get("envelopes", envelopes)
    for key in set(g.envelope for g in geometries):
        spec = records[key]
        for field in ("wwr", "infiltration_ach"):
            if field in overrides:
                spec[field] = number(overrides[field], field, high=1 if field == "wwr" else None)
        if "opaque_u_scale" in overrides:
            for element, ctype in input_scaling.OPAQUE_ELEMENTS.items():
                if element in spec:
                    spec[element] = input_scaling.scale_construction_u(
                        spec[element], ctype, scales["opaque_u_scale"], label=f"envelope {key!r} {element}")
        if "window_u_scale" in overrides and "window" in spec and scales["window_u_scale"] != 1.0:
            spec["window"] = dict(spec["window"], u_value=spec["window"]["u_value"] * scales["window_u_scale"])
    write_json(config["inputs"]["envelopes"], envelopes)
    schedules = load_json(config["inputs"]["schedules"])
    records = schedules.get("end_uses", schedules)
    for key in {z.end_use for g in geometries for z in g.zones}:
        for field in ("heating_setpoint", "cooling_setpoint"):
            if field + "_C" in overrides:
                # A scalar deliberately replaces the entire profile. Infiltration
                # has a schedule override too; update that if it is present.
                records[key][field] = number(overrides[field + "_C"], field, low=-100, high=100)
        if "infiltration_ach" in overrides and "infiltration_ach" in records[key]:
            records[key]["infiltration_ach"] = overrides["infiltration_ach"]
        if end_use_scales:
            records[key] = input_scaling.scale_end_use(records[key], **end_use_scales)
    write_json(config["inputs"]["schedules"], schedules)
    write_json(out / "project.json", config)
    energy_path = overrides.get("energy_config", setup.get("energy_config"))
    if energy_path:
        from .Energy_carriers.config import EnergyConfig
        energy = load_json(energy_path)
        for g in geometries:
            plant = energy["buildings"][g.building_id]
            for key, group in [("pv_roof_fraction", "pv"), ("solar_thermal_roof_fraction", "solar_thermal")]:
                if key in overrides:
                    plant[group]["roof_coverage"] = number(overrides[key], key, high=1)
        if "heating_generation_scale" in overrides:
            _scale_heating_generation(energy, [g.building_id for g in geometries], scales["heating_generation_scale"])
        EnergyConfig.from_dict(energy)
        write_json(out / "energy.json", energy)
    pipeline = {"schema_version": "1.0", "project_config": "project.json", "energy_config": "energy.json"}
    if setup.get("pipeline_template"):
        source = Path(setup["pipeline_template"])
        pipeline = deepcopy(load_json(source))
        for key in ("asset_results", "resolved_quantities"):
            if pipeline.get("assessment", {}).get("enabled") and pipeline["assessment"].get(key):
                original = (source.parent / pipeline["assessment"][key]).resolve()
                dest = folder / original.name
                if dest.exists():
                    dest = folder / (key + original.suffix)
                shutil.copyfile(original, dest)
                pipeline["assessment"][key] = str(dest)
        pipeline.update(project_config="project.json", energy_config="energy.json")
    if energy_path:
        write_json(out / "pipeline.json", pipeline)
    # Ensure concurrent source edits cannot silently alter a prepared design.
    if dependencies(setup, overrides) != provenance:
        raise ValueError("Source inputs changed while preparing; retry with stable files")
    write_json(out / "preparation.json", {"schema_version": "1.0", "status": "complete",
        "setup": setup, "overrides": overrides, "source_hashes": provenance,
        "geometry_format": geometry_format, "buildings": [g.building_id for g in geometries],
        "scope": "forward physical inputs; quantities do not resize plants; interfaces uncoupled"})
    return out


HEATING_SERVICES = ("zone_heating", "ahu_heating")


def _scale_heating_generation(energy: dict, building_ids: list, s: float) -> None:
    """Every performance coefficient of the setup buildings' heating technologies x s (in place).

    A technology that any building of the energy configuration also uses for another service is
    refused: the scale would leak into that service.
    """
    technologies = energy["technologies"]
    targets = set()
    for building_id in building_ids:
        services = energy["buildings"][str(building_id)]["services"]
        targets |= {services[k] for k in HEATING_SERVICES if k in services}
    for building_id, building in energy["buildings"].items():
        for service, tech in building.get("services", {}).items():
            if tech in targets and service not in HEATING_SERVICES:
                raise ValueError(f"heating_generation_scale: technology {tech!r} also serves {service!r} of building "
                                 f"{building_id}; the scale would change that service too")
        for moisture, route in building.get("moisture_services", {}).items():
            tech = building.get("services", {}).get("zone_" + route) if route in ("heating", "cooling") else route
            if tech in targets:
                raise ValueError(f"heating_generation_scale: technology {tech!r} also serves {moisture} of building "
                                 f"{building_id}; the scale would change that service too")
    for tech in sorted(targets):
        technologies[tech]["performance"] = input_scaling.scale_performance(technologies[tech]["performance"], s)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    from .validation import preflight
    out = prepare_setup(args.config, args.output)
    kind = "pipeline" if (out / "energy.json").exists() else "project"
    result = preflight(out / ("pipeline.json" if kind == "pipeline" else "project.json"), kind)
    write_json(out / "preflight.json", result)
    print(f"Prepared {out}; preflight {result['status']}")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
