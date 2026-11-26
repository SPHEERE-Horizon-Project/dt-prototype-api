"""Shared direct-beam obstruction for extruded GeoJSON scenes.

All lengths are metres, azimuths compass degrees and factors retained fractions.
The scene consists of vertical rectangular walls. Rays towards an above-horizon
sun intersect those rectangles analytically; no meshing library is required.
This also covers horizontal roof receivers, concave footprints and courtyards.
Diffuse sky obstruction, reflections between buildings and PV electrical mismatch
are deliberately outside this direct-beam model. See docs/shading.md.
"""
from __future__ import annotations

import csv
import hashlib
import math
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd


def time_hash(weather):
    return hashlib.sha256(weather.df.index.asi8.tobytes()).hexdigest()


def validate_options(options=None):
    """Validate controls once, including parameters used in scenario analysis."""
    cfg = dict(options or {})
    allowed = {"mode", "factors_file", "sample_spacing_m", "max_samples_axis", "roles"}
    if set(cfg) - allowed:
        raise ValueError(f"Unknown shading options: {sorted(set(cfg)-allowed)}")
    cfg.setdefault("mode", "off")
    cfg.setdefault("sample_spacing_m", 5.0)
    cfg.setdefault("max_samples_axis", 6)
    cfg.setdefault("roles", {})
    if cfg["mode"] not in ("off", "supplied", "detailed"):
        raise ValueError("shading.mode must be off, supplied or detailed")
    spacing = cfg["sample_spacing_m"]
    if isinstance(spacing, bool) or not isinstance(spacing, (int, float)) or not math.isfinite(spacing) or spacing <= 0:
        raise ValueError("sample_spacing_m must be finite and positive")
    if type(cfg["max_samples_axis"]) is not int or not 1 <= cfg["max_samples_axis"] <= 32:
        raise ValueError("max_samples_axis must be an integer in [1,32]")
    if not isinstance(cfg["roles"], dict) or any(v not in ("simulate", "obstacle", "ignore") for v in cfg["roles"].values()):
        raise ValueError("shading.roles maps building IDs to simulate, obstacle or ignore")
    if cfg["mode"] == "supplied" and not cfg.get("factors_file"):
        raise ValueError("supplied shading requires factors_file")
    if cfg["mode"] != "supplied" and cfg.get("factors_file"):
        raise ValueError("factors_file is only valid in supplied mode (prevents double counting)")
    return cfg


def _inside(points, rings):
    """Even/odd polygon test, including holes, for deterministic roof sampling."""
    inside = np.zeros(len(points), dtype=bool)
    x, y = points.T
    for ring in rings:
        for a, b in zip(ring, ring[1:]):
            if a[1] == b[1]:
                continue
            crossing = ((a[1] > y) != (b[1] > y)) & (x < (b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])
            inside ^= crossing
    return inside


def sample_points(surface, spacing, cap):
    """Equal-area midpoint samples. Cap bounds cost; refinement checks accuracy."""
    if surface.surface_type == "ExtWall" and surface.vertices:
        v = np.asarray(surface.vertices, float)
        a, b = v[0], v[1]
        nu = min(cap, max(1, math.ceil(np.linalg.norm(b-a)/spacing)))
        nz = min(cap, max(1, math.ceil((v[:,2].max()-v[:,2].min())/spacing)))
        u, z = np.meshgrid((np.arange(nu)+0.5)/nu, (np.arange(nz)+0.5)/nz)
        points = a + u.ravel()[:,None]*(b-a)
        points[:,2] = v[:,2].min() + z.ravel()*(v[:,2].max()-v[:,2].min())
        return points
    if surface.surface_type == "Roof" and surface.rings:
        outer = np.concatenate([np.asarray(r, float) for r in surface.rings])
        lo, hi = outer.min(axis=0), outer.max(axis=0)
        # Refine sparse concave polygons until at least one interior point exists.
        for multiplier in (1, 2, 4, 8):
            n = np.minimum(cap*multiplier, np.maximum(1, np.ceil((hi-lo)/spacing).astype(int)*multiplier))
            x, y = np.meshgrid(lo[0]+(np.arange(n[0])+0.5)*(hi[0]-lo[0])/n[0],
                               lo[1]+(np.arange(n[1])+0.5)*(hi[1]-lo[1])/n[1])
            xy = np.column_stack((x.ravel(), y.ravel()))
            xy = xy[_inside(xy, surface.rings)]
            if len(xy):
                return np.column_stack((xy, np.full(len(xy), surface.vertices[0][2])))
        raise ValueError(f"No roof samples for {surface.surface_id}; refine sampling")
    raise ValueError(f"Detailed shading requires spatial geometry for {surface.surface_id}")


def beam_visibility(points, blockers, elevation, azimuth):
    """Area-mean visibility; intersections use exact solar direction, not bins.

    Rays are parameterised by horizontal travel distance. Each blocker is a
    vertical rectangle: solve its XY segment intersection, then test ray height.
    Zero-distance hits are excluded, allowing a wall's own plane and adjoining
    coplanar zone pieces without excluding the rest of its building.
    """
    el, az = np.radians(elevation), np.radians(azimuth)
    directions = np.column_stack((np.sin(az), np.cos(az)))
    slope = np.tan(el)
    blocked = np.zeros((len(points), len(el)), dtype=bool)
    for vertices in blockers:
        v = np.asarray(vertices, float)
        a, edge = v[0,:2], v[1,:2]-v[0,:2]
        den = directions[:,0]*edge[1]-directions[:,1]*edge[0]
        safe = np.abs(den) > 1e-10
        q = a-points[:,:2]
        # Broadcasting retains only samples x timesteps, never a scene-sized cube.
        t = np.divide(q[:,0,None]*edge[1]-q[:,1,None]*edge[0], den,
                      out=np.full(blocked.shape, -1.0), where=safe)
        u = np.divide(q[:,0,None]*directions[:,1]-q[:,1,None]*directions[:,0], den,
                      out=np.full(blocked.shape, -1.0), where=safe)
        height = points[:,2,None] + t*slope
        blocked |= ((t > 1e-5) & (u >= -1e-9) & (u <= 1+1e-9)
                    & (height >= v[:,2].min()-1e-8) & (height <= v[:,2].max()+1e-8))
        if blocked.all():
            break
    return 1.0-blocked.mean(axis=0)


def corrected_irradiance(spec, weather):
    """One correction path for 1C, 2C, monthly solvers and renewable production.

    Diffuse plus reflected irradiance is preserved exactly. In particular the
    multiplier NEVER multiplies global POA, fixing the legacy 1C convention.
    """
    glob, direct = weather.irradiance_columns(spec.azimuth, spec.tilt)
    g, b = weather.df[glob].to_numpy(), weather.df[direct].to_numpy()
    if spec.beam_factors is None:
        return g, b
    f = np.asarray(spec.beam_factors, float)
    if f.size == 12 and not spec.shading_time_hash:
        f = f[weather.df.index.month-1]
    elif f.shape != b.shape or spec.shading_time_hash != time_hash(weather):
        raise ValueError(f"Shading/weather time axis mismatch for {spec.surface_id}")
    if not np.isfinite(f).all() or (f < 0).any() or (f > 1).any():
        raise ValueError("Beam factors must be finite retained fractions in [0,1]")
    return g-b+b*f, b*f


def window_factors(window, index):
    """Seasonal glazing factors REPLACE the annual factor, never multiply it."""
    summer = np.isin(index.month, window.summer_months)
    winter_value = window.shading_coef if window.shading_coef_winter is None else window.shading_coef_winter
    summer_value = window.shading_coef if window.shading_coef_summer is None else window.shading_coef_summer
    return np.where(summer, summer_value, winter_value)


def _load_factors(path, receivers):
    lookup = {(str(b.building_id), z.zone_label, str(i)): s
              for b in receivers for z in b.zones for i,s in enumerate(z.surfaces)
              if s.surface_type in ("ExtWall", "Roof")}
    values = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        required = {"building_id", "zone_id", "surface_index", "month", "beam_factor"}
        if not required.issubset(rows.fieldnames or []):
            raise ValueError(f"Shading CSV requires {sorted(required)}")
        for row in rows:
            key = (row["building_id"], row["zone_id"], row["surface_index"])
            if key not in lookup:
                raise ValueError(f"Unknown shading surface {key}")
            month, factor = int(row["month"]), float(row["beam_factor"])
            if not 1 <= month <= 12 or not math.isfinite(factor) or not 0 <= factor <= 1:
                raise ValueError(f"Invalid monthly beam factor for {key}")
            entry = values.setdefault(key, {})
            if month in entry:
                raise ValueError(f"Duplicate shading month for {key}")
            entry[month] = factor
    for key, months in values.items():
        if len(months) != 12:
            raise ValueError(f"Expected twelve shading months for {key}")
        lookup[key].beam_factors = [months[m] for m in range(1,13)]
    # Unlisted surfaces explicitly retain f=1. Diagnostics record this policy.


def prepare_shading(geometries, weather, options=None):
    """Select receivers independently from obstruction mode and return provenance."""
    started = time.perf_counter()
    cfg = validate_options(options)
    ids = {str(b.building_id) for b in geometries}
    if set(cfg["roles"])-ids:
        raise ValueError("shading.roles references unknown building IDs")
    roles = {str(b.building_id): cfg["roles"].get(str(b.building_id), b.simulation_role) for b in geometries}
    receivers = [b for b in geometries if roles[str(b.building_id)] == "simulate"]
    if not receivers:
        raise ValueError("At least one building must have simulation role simulate")
    samples = 0
    for b in geometries:
        for s in b.surfaces:
            s.beam_factors = None
            s.shading_time_hash = ""
    if cfg["mode"] == "supplied":
        _load_factors(cfg["factors_file"], receivers)
    elif cfg["mode"] == "detailed":
        blockers = [s.vertices for b in geometries if roles[str(b.building_id)] != "ignore"
                    for s in b.surfaces if s.surface_type == "ExtWall" and s.vertices]
        if any(not s.vertices for b in geometries if roles[str(b.building_id)] != "ignore"
               for s in b.surfaces if s.surface_type in ("ExtWall", "Roof")):
            raise ValueError("Detailed shading requires GeoJSON spatial geometry; tabular geometry cannot supply it")
        for building in receivers:
            for spec in building.surfaces:
                if spec.surface_type not in ("ExtWall", "Roof"):
                    continue
                _, col = weather.irradiance_columns(spec.azimuth, spec.tilt)
                active = (weather.df[col].to_numpy() > 0) & (weather.df.sun_elevation.to_numpy() > 0)
                points = sample_points(spec, cfg["sample_spacing_m"], cfg["max_samples_axis"])
                samples += len(points)
                f = np.ones(weather.n_steps)
                f[active] = beam_visibility(points, blockers, weather.df.sun_elevation.to_numpy()[active],
                                            weather.df.sun_azimuth.to_numpy()[active])
                spec.beam_factors = f.tolist()
                spec.shading_time_hash = time_hash(weather)
    report = dict(method="extruded_rectangles_sampled_direct_v1", **{**cfg, "roles":roles},
                  receiver_buildings=len(receivers), sample_points=samples,
                  unlisted_supplied_surfaces="unshaded", seconds=time.perf_counter()-started,
                  time_axis_sha256=time_hash(weather), geometry_sha256=hashlib.sha256(repr([
                      (b.building_id, [(s.vertices,s.rings) for s in b.surfaces]) for b in geometries]).encode()).hexdigest())
    return receivers, report


def monthly_shading(buildings, weather):
    """Export energy-weighted factors, not a fraction of shaded clock hours.

    Zero denominators remain undefined (NaN), never a fictitious loss. Window
    gains include seasonal glazing factors so the standalone adapter can import
    the resulting gains once, without multiplying a second shading factor.
    """
    rows = []
    dt = weather.timestep_seconds/3.6e6  # W/m2 -> kWh/m2
    for building in buildings:
        for zone in building.zones:
            w = zone.envelope.window
            for i, spec in enumerate(zone.geometry.surfaces):
                if spec.surface_type not in ("ExtWall", "Roof"):
                    continue
                gc, bc = weather.irradiance_columns(spec.azimuth, spec.tilt)
                g, b = weather.df[gc].to_numpy(), weather.df[bc].to_numpy()
                sg, sb = corrected_irradiance(spec, weather)
                area = (spec.area*zone.envelope.wwr
                        if spec.surface_type == "ExtWall" and spec.boundary_condition != "adiabatic" else 0.0)
                aperture = area*w.shgc*(1-w.frame_factor)*window_factors(w,weather.df.index)
                for month in range(1,13):
                    mask = weather.df.index.month == month
                    h, hb, hs, hbs = [float(v[mask].sum()*dt) for v in (g,b,sg,sb)]
                    rows.append(dict(building_id=building.geometry.building_id, zone_id=zone.geometry.zone_label,
                        surface_index=i, surface_id=spec.surface_id, month=month, azimuth_deg=spec.azimuth,
                        tilt_deg=spec.tilt, area_m2=spec.area, unshaded_global_kWh_m2=h,
                        unshaded_beam_kWh_m2=hb, shaded_global_kWh_m2=hs, shaded_beam_kWh_m2=hbs,
                        beam_factor=hbs/hb if hb else np.nan, global_factor=hs/h if h else np.nan,
                        window_gain_kWh=float((aperture*(sb+0.9*(sg-sb)))[mask].sum()*dt)))
    return pd.DataFrame(rows)


def export_shading(district, directory):
    """Common diagnostic/export boundary used by every runner.

    Aggregation sums window gains, not factors. It therefore preserves area,
    SHGC, frame and seasonal-factor weighting across unlike receiving surfaces.
    """
    directory = Path(directory)
    (directory/"shading.json").write_text(json.dumps(district.shading_report, indent=2), encoding="utf-8")
    surfaces = monthly_shading(district.buildings, district.weather)
    surfaces.to_csv(directory/"shading_monthly.csv", index=False)
    zones = surfaces.groupby(["building_id","zone_id","month"], as_index=False).window_gain_kWh.sum()
    totals = surfaces.groupby(["building_id","month"], as_index=False).window_gain_kWh.sum()
    totals["zone_id"] = "__building__"
    gains = pd.concat([zones,totals],ignore_index=True).rename(columns={"window_gain_kWh":"window_solar_gain_kWh"})
    gains["period_id"] = [f"{district.weather.df.index[0].year}-{m:02d}" for m in gains.month]
    gains.to_csv(directory/"shading_window_monthly.csv", index=False)
