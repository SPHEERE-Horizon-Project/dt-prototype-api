"""Building facts: reference areas, envelope U-values and envelope conductance.

One long table per project, ``building_facts.csv``, with the columns
``building_id, zone_id, fact_id, value, unit, source``. A blank ``zone_id``
means the whole building. The facts are taken from the preprocessed geometry
and envelope exactly as the thermal solvers receive them, so they need no
simulation and add no assumption of their own.

==========================  ======  =============================================
fact_id                     unit    definition
==========================  ======  =============================================
gross_floor_area_m2         m2      footprint area x number of floors (both are
                                    building-wide geometry fields); building only
net_floor_coeff             -       GeoJSON ``NetFloorCoeff``; when the property
                                    is absent the geometry reader applies 1 and the
                                    row says so; for tabular input it is derived as
                                    net / gross; building only
net_conditioned_area_m2     m2      sum of zone net floor areas; must equal gross x
                                    coefficient within 1e-6 relative, and the
                                    coefficient must lie in (0, 1]
area_<class>_m2             m2      thermally exposed area of the class
u_mean_<class>_W_m2K        W/m2K   area-weighted mean U over exposed surfaces
u_max_<class>_W_m2K         W/m2K   largest U over exposed surfaces
ua_envelope_W_K             W/K     sum of U x A over exposed surfaces
==========================  ======  =============================================

Classes: ``wall`` is the opaque part of ``ExtWall`` and ``window`` its glazed
part, split by the envelope window-to-wall ratio as in every solver; ``roof``
is ``Roof`` and ``floor`` is ``GroundFloor``. U-values are
``ConstructionSpec.u_value`` (air to air, with the fixed surface films) and
``WindowSpec.u_value``. The GroundFloor value includes the 0.7 ground-contact
factor that all solvers apply, so it is the effective value seen by the models,
not the U of the construction itself.

A surface with ``boundary_condition = adiabatic`` is excluded from the areas,
the U-value statistics and the conductance, as it is from the solvers'
transmission terms. ``ua_envelope_W_K`` therefore equals the sum over zones of
the 5R1C transmission conductances ``H_tr_op + H_tr_w``.

A class with no exposed area has ``area_<class>_m2 = 0`` and no U-value rows:
a missing statistic is left out, never written as zero.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path

import pandas as pd

from dt_prototype.common.json_io import load_json
from dt_prototype.common.preprocessing.geometry import _prop
from dt_prototype.common.surface_boundaries import is_external_surface

FACT_COLUMNS = ("building_id", "zone_id", "fact_id", "value", "unit", "source")
FACTS_FILENAME = "building_facts.csv"
RELATIVE_TOLERANCE = 1e-6
SURFACE_CLASSES = ("wall", "roof", "floor", "window")
_OPAQUE_CLASS = {"ExtWall": "wall", "Roof": "roof", "GroundFloor": "floor"}
_U_SOURCE = {
    "wall": "ConstructionSpec.u_value of ExtWall, opaque part",
    "roof": "ConstructionSpec.u_value of Roof",
    "floor": "ConstructionSpec.u_value of GroundFloor, including the 0.7 ground-contact factor",
    "window": "WindowSpec.u_value, glazed part of ExtWall (window-to-wall ratio)",
}


@dataclass(frozen=True)
class NetFloorCoefficient:
    """Declared net/gross floor-area coefficient of one building."""

    value: float
    source: str


def declared_net_floor_coefficients(geojson_path: str | Path) -> dict[str, NetFloorCoefficient]:
    """``NetFloorCoeff`` per building id, read with the geometry reader's own rules.

    The property lookup, the building id and the default of 1 when the
    property is absent are those of
    :func:`dt_prototype.common.preprocessing.geometry.building_geometry_from_feature`.
    """
    data = load_json(geojson_path)
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError(f"{geojson_path}: expected a GeoJSON FeatureCollection")
    coefficients: dict[str, NetFloorCoefficient] = {}
    for feature in data.get("features", []):
        props = feature.get("properties", {})
        building_id = str(_prop(props, "id", "Name", default="0"))
        raw = _prop(props, "NetFloorCoeff")
        if raw is None:
            coefficient = NetFloorCoefficient(1.0, "geojson NetFloorCoeff absent; geometry reader applies 1")
        else:
            coefficient = NetFloorCoefficient(float(raw), "geojson NetFloorCoeff")
        if building_id in coefficients:
            raise ValueError(f"{geojson_path}: duplicate building id {building_id!r}")
        coefficients[building_id] = coefficient
    return coefficients


def _check_coefficient(building_id: str, value: float) -> None:
    if isinstance(value, bool) or not math.isfinite(value) or not 0.0 < value <= 1.0:
        raise ValueError(f"Building {building_id!r}: net floor coefficient {value!r} is not in (0, 1]")


def _surface_terms(zone_input) -> list[tuple[str, float, float]]:
    """(class, exposed area, U) for every thermally exposed envelope part of a zone."""
    envelope = zone_input.envelope
    terms = []
    for spec in zone_input.geometry.surfaces:
        if spec.surface_type not in _OPAQUE_CLASS:
            continue
        if not is_external_surface(spec.surface_type, spec.boundary_condition):
            continue
        construction = envelope.constructions[spec.surface_type]
        glazed = spec.area * envelope.wwr if spec.surface_type == "ExtWall" else 0.0
        opaque = spec.area - glazed
        terms.append((_OPAQUE_CLASS[spec.surface_type], opaque, construction.u_value))
        if glazed > 0.0:
            terms.append(("window", glazed, envelope.window.u_value))
    return terms


def _envelope_rows(building_id: str, zone_id: str, terms) -> list[dict]:
    rows = []
    for surface_class in SURFACE_CLASSES:
        selected = [(area, u) for kind, area, u in terms if kind == surface_class and area > 0.0]
        area = sum(item[0] for item in selected)
        rows.append(dict(building_id=building_id, zone_id=zone_id, fact_id=f"area_{surface_class}_m2",
                         value=area, unit="m2", source="thermally exposed surfaces"))
        if area > 0.0:
            rows.append(dict(building_id=building_id, zone_id=zone_id,
                             fact_id=f"u_mean_{surface_class}_W_m2K",
                             value=sum(a * u for a, u in selected) / area, unit="W/m2K",
                             source=f"area-weighted mean of {_U_SOURCE[surface_class]}"))
            rows.append(dict(building_id=building_id, zone_id=zone_id,
                             fact_id=f"u_max_{surface_class}_W_m2K",
                             value=max(u for _, u in selected), unit="W/m2K",
                             source=f"maximum of {_U_SOURCE[surface_class]}"))
    rows.append(dict(building_id=building_id, zone_id=zone_id, fact_id="ua_envelope_W_K",
                     value=sum(area * u for _, area, u in terms), unit="W/K",
                     source="sum of U x A over thermally exposed surfaces (5R1C H_tr_op + H_tr_w)"))
    return rows


def building_facts(district, coefficients: dict[str, NetFloorCoefficient] | None = None) -> pd.DataFrame:
    """Facts table for a preprocessed district (pure; no file access).

    ``coefficients`` holds the declared net floor coefficient per building id
    (GeoJSON route). When it is ``None`` the coefficient is derived as net /
    gross and labelled ``derived`` (tabular route). Either way the coefficient
    must lie in (0, 1] and net must equal gross x coefficient.
    """
    rows: list[dict] = []
    for building in district.buildings:
        geometry = building.geometry
        building_id = str(geometry.building_id)
        gross = geometry.footprint_area * geometry.n_floors
        if not (math.isfinite(gross) and gross > 0.0):
            raise ValueError(f"Building {building_id!r}: gross floor area must be positive")
        net = sum(zone.geometry.net_floor_area for zone in building.zones)
        if coefficients is None:
            coefficient = NetFloorCoefficient(net / gross, "derived: net conditioned area / gross floor area")
        elif building_id not in coefficients:
            raise ValueError(f"Building {building_id!r}: no declared net floor coefficient")
        else:
            coefficient = coefficients[building_id]
        _check_coefficient(building_id, coefficient.value)
        expected = gross * coefficient.value
        if abs(net - expected) > RELATIVE_TOLERANCE * expected:
            raise ValueError(f"Building {building_id!r}: net conditioned area {net!r} m2 differs from "
                             f"gross {gross!r} m2 x coefficient {coefficient.value!r}")
        rows += [
            dict(building_id=building_id, zone_id="", fact_id="gross_floor_area_m2", value=gross,
                 unit="m2", source="footprint area x number of floors"),
            dict(building_id=building_id, zone_id="", fact_id="net_floor_coeff", value=coefficient.value,
                 unit="-", source=coefficient.source),
            dict(building_id=building_id, zone_id="", fact_id="net_conditioned_area_m2", value=net,
                 unit="m2", source="sum of zone net floor areas"),
        ]
        rows += _envelope_rows(building_id, "", [term for zone in building.zones for term in _surface_terms(zone)])
        for zone in building.zones:
            zone_id = str(zone.geometry.zone_label)
            rows.append(dict(building_id=building_id, zone_id=zone_id, fact_id="net_conditioned_area_m2",
                             value=zone.geometry.net_floor_area, unit="m2", source="zone net floor area"))
            rows += _envelope_rows(building_id, zone_id, _surface_terms(zone))
    frame = pd.DataFrame(rows, columns=list(FACT_COLUMNS))
    keys = frame[["building_id", "zone_id", "fact_id"]]
    if keys.duplicated().any():
        raise ValueError(f"Duplicate facts: {keys[keys.duplicated()].to_dict('records')}")
    return frame


def project_facts(project) -> pd.DataFrame:
    """Facts of a loaded :class:`~dt_prototype.common.project.ProjectInputs`."""
    district = project.preprocess()
    coefficients = None
    if project.configuration["inputs"]["geometry_format"] == "geojson":
        coefficients = declared_net_floor_coefficients(project.paths["geometry"])
    return building_facts(district, coefficients)


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_building_facts(config_path: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    """Write ``building_facts.csv`` and ``manifest.json`` into a new directory."""
    import importlib.metadata
    import sys
    from datetime import datetime, timezone

    from dt_prototype import __version__
    from dt_prototype.common.project import ProjectInputs

    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    project = ProjectInputs.load(config_path)
    facts = project_facts(project)
    output.mkdir(parents=True)
    facts_path = output / FACTS_FILENAME
    # repr keeps every digit, so values read back with float_precision="round_trip"
    # equal the computed ones exactly (pandas' default float output does not).
    facts.assign(value=[repr(float(value)) for value in facts["value"]]).to_csv(facts_path, index=False)
    code = [Path(__file__), Path(__file__).parent / "preprocessing" / "geometry.py",
            Path(__file__).parent / "preprocessing" / "tabular_geometry.py",
            Path(__file__).parent / "preprocessing" / "archetypes.py",
            Path(__file__).parent / "surface_boundaries.py", Path(__file__).parent / "constants.py"]
    manifest = dict(
        schema_version="1.0", status="complete", tool="dt-building-facts", version=__version__,
        timestamp_utc=datetime.now(timezone.utc).isoformat(), python=sys.version,
        dependencies={name: importlib.metadata.version(name) for name in ("numpy", "pandas")},
        command=command, configuration_path=str(project.config_path),
        geometry_format=project.configuration["inputs"]["geometry_format"],
        input_hashes=project.hashes(), buildings=int(facts["building_id"].nunique()), rows=len(facts),
        outputs={FACTS_FILENAME: _sha256(facts_path)},
        relative_tolerance_net_area=RELATIVE_TOLERANCE,
        code_hashes={path.relative_to(Path(__file__).parents[1]).as_posix(): _sha256(path) for path in code},
    )
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return output


def main(argv: list[str] | None = None) -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Reference areas, U-values and envelope conductance per building")
    parser.add_argument("--config", type=Path, required=True, help="Project configuration JSON")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    command = list(sys.argv) if argv is None else ["dt-building-facts", *argv]
    result = write_building_facts(args.config, args.output, command)
    print(f"Building facts written: {result / FACTS_FILENAME}")
