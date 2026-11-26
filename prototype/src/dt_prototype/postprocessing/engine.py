"""Catalogue-driven KPI calculation: settings -> streams -> rules -> tables.

Outputs, written into a new directory:

- ``kpis.csv``: one row per KPI value (columns :data:`KPI_COLUMNS`);
- ``coverage.csv``: every catalogue row exactly once, with its outcome;
- ``settings.json``: the settings as read;
- ``postprocessing.json``: hashes of the settings, catalogue, every source
  file and the code, the conventions applied and the output hashes.

Building rows use one building's numerator and denominator. Portfolio rows
use the sum of numerators over the sum of denominators of all buildings of a
run and year, never a mean of building ratios. A zero denominator gives a
blank value with status ``undefined_zero_denominator``.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from dt_prototype import __version__
from . import derived
from .catalogue import CatalogueRow, load_catalogue
from .rules import COMPLETE, RULES
from .settings import Settings, load_settings
from .streams import (IDENTITY, SERVICE_KEYS, EnergyRun, Facts, facts_with_reference_areas, read_assessment,
                      read_energy_run, read_facts, read_recorded, read_reference_areas, read_targets, sha256)
from .tables import COVERAGE_COLUMNS, KPI_COLUMNS, OUTCOMES, MissingInput, record, unit_of  # noqa: F401

RUN_STREAMS = ("energy.annual", "service.annual", "energy.manifest")
MISSING_FACT = "missing_fact"


def _stream_frame(run: EnergyRun, stream: str) -> tuple[pd.DataFrame, list[str]]:
    if stream == "energy.annual":
        return run.annual, []
    if stream == "service.annual":
        return run.service, list(SERVICE_KEYS)
    if stream == "energy.manifest":
        return run.plant, []
    raise ValueError(f"stream {stream} is not read from energy runs")


def _filtered(frame: pd.DataFrame, reference, label: str) -> pd.DataFrame:
    for key, values in reference.filters:
        if key not in frame:
            raise ValueError(f"{label}: filter column {key!r} is not in stream {reference.stream}")
        frame = frame[frame[key].isin(values)]
    if reference.column not in frame:
        raise ValueError(f"{label}: column {reference.column!r} is not in stream {reference.stream}")
    return frame


def _factor(row: CatalogueRow, settings: Settings) -> float:
    name = row.params.get("factor_setting")
    if name is None:
        return row.factor
    if name not in settings.factor_settings:
        raise ValueError(f"{row.kpi_id}:{row.variant}: unknown factor_setting {name!r}")
    value = settings.factor_settings[name]
    if value is None:
        raise MissingInput(f"settings.{name} is null")
    return float(value)


_unit = unit_of
_record = record


def _apply(row, numerator, denominator, factor):
    rule = RULES[row.rule_kind]
    if row.rule_kind == "scaled":
        return rule(numerator, factor)
    return rule(numerator, denominator, factor)


def _run_rows(row: CatalogueRow, run: EnergyRun, facts: Facts | None, settings: Settings, factor: float) -> list[dict]:
    label = f"{row.kpi_id}:{row.variant}"
    frame, stream_keys = _stream_frame(run, row.numerator.stream)
    frame = _filtered(frame, row.numerator, label)
    group = list(row.group_by)
    if set(group) - set(stream_keys):
        raise ValueError(f"{label}: group_by columns {group} are not identity columns of {row.numerator.stream}")
    columns = [row.numerator.column]
    if row.rule_kind == "ratio":
        if row.denominator.column not in frame:
            raise ValueError(f"{label}: column {row.denominator.column!r} is not in stream {row.denominator.stream}")
        columns.append(row.denominator.column)
    if frame.empty:
        return []
    keys = IDENTITY + group
    frame = frame.groupby(keys, as_index=False, sort=True)[columns].sum()
    if row.rule_kind == "intensity":
        area = facts.area(settings.area_basis)
        frame = frame.assign(_denominator=frame.building_id.map(area))
        if frame._denominator.isna().any():
            missing = sorted(frame.building_id[frame._denominator.isna()].unique())
            raise ValueError(f"{label}: no {settings.area_basis} in the facts for buildings {missing}")
    elif row.rule_kind == "ratio":
        frame = frame.assign(_denominator=frame[row.denominator.column])
    else:
        frame = frame.assign(_denominator=0.0)
    unit = _unit(row, run.currency)
    selection = run.selection
    common = dict(scenario_id=selection.scenario_id, sample_id=selection.sample_id, source_run_id=selection.run_id)
    monthly_status = row.params.get("monthly_status")

    def status_of(statuses, resolutions):
        # Rows of monthly-resolution runs may carry a declared assumption status.
        statuses = np.asarray(statuses, dtype=object)
        if not monthly_status:
            return statuses
        monthly = np.asarray(resolutions, dtype=object) == "monthly"
        return np.where((statuses == COMPLETE) & monthly, monthly_status, statuses)

    def boundary(values: dict) -> str:
        if not group:
            return row.params.get("boundary_id", "")
        return "|".join(f"{key}={values[key]}" for key in group)

    records = []
    if "building" in row.scopes:
        values, statuses = _apply(row, frame[row.numerator.column], frame._denominator, factor)
        for item, value, status in zip(frame.to_dict("records"), values, status_of(statuses, frame.resolution)):
            records.append(_record(row, "building", unit, value, status, building_id=item["building_id"],
                                   model=item["model"], representation=item["representation"],
                                   resolution=item["resolution"], period=item["year"],
                                   boundary_id=boundary(item), **common))
    if "portfolio" in row.scopes:
        for key, part in frame.groupby(["year", *group], sort=True):
            key = key if isinstance(key, tuple) else (key,)
            if part.model.nunique() != 1 or part.resolution.nunique() != 1:
                raise ValueError(f"{label}: a portfolio value needs one model and resolution")
            values, statuses = _apply(row, [part[row.numerator.column].sum()], [part._denominator.sum()], factor)
            item = dict(zip(["year", *group], key))
            resolution = part.resolution.iloc[0]
            records.append(_record(row, "portfolio", unit, values[0], status_of(statuses, [resolution])[0],
                                   model=part.model.iloc[0],
                                   representation="|".join(sorted(part.representation.unique())),
                                   resolution=resolution, period=item["year"], boundary_id=boundary(item), **common))
    return records


def _facts_rows(row: CatalogueRow, facts: Facts, factor: float) -> list[dict]:
    unit = _unit(row, None)
    records = []
    for building_id in sorted(facts.frame.building_id.unique()):
        fact = facts.value(building_id, row.numerator.column)
        if fact is None:
            records.append(_record(row, "building", unit, np.nan, MISSING_FACT, building_id=building_id,
                                   resolution="static", source_run_id="facts"))
            continue
        values, statuses = _apply(row, [fact], [0.0], factor)
        records.append(_record(row, "building", unit, values[0], statuses[0], building_id=building_id,
                               resolution="static", source_run_id="facts"))
    return records


def evaluate(row: CatalogueRow, settings: Settings, facts: Facts | None, runs: list[EnergyRun],
             context: derived.Context | None = None):
    """Outcome, reason and KPI records for one catalogue row (compliance rows: see calculate)."""
    if row.status != "active":
        return row.status, row.notes, []
    if not settings.selected(row.kpi_id, row.variant):
        return "not_selected", "not in settings.select", []
    context = context or derived.Context(settings, [], facts, runs)
    label = f"{row.kpi_id}:{row.variant}"
    try:
        if row.rule_kind == "renewable_share":
            if row.params["method"] not in settings.renewable_methods:
                return "not_selected", "method not listed in settings.renewable_share.methods", []
            return _computed(derived.renewable_rows(row, context), row)
        if row.rule_kind == "recorded":
            records = derived.recorded_rows(row, context)
            if not records:
                return "recorded_missing", "no row in the recorded KPIs", []
            return "computed", "", records
        if row.rule_kind == "delta":
            return _computed(derived.delta_rows(row, context), row)
        if row.rule_kind == "payback":
            return _computed(derived.payback_rows(row, context), row)
        if row.rule_kind in ("model_metric", "model_parameter", "mv"):
            from . import inverse
            function = {"model_metric": inverse.metric_rows, "model_parameter": inverse.parameter_rows,
                        "mv": inverse.mv_rows}[row.rule_kind]
            return _computed(function(row, context), row)
        if row.rule_kind == "gap":
            from .alignment import gap_rows
            return _computed(gap_rows(row, context), row)
        if row.rule_kind == "exceedance":
            if not settings.comfort.enabled:
                return "not_selected", "comfort.enabled is false", []
            if facts is None or facts.areas_only or facts.zones.empty:
                raise MissingInput("comfort KPIs need building_facts.csv with zone rows")
            from .comfort import comfort_rows
            return _computed(comfort_rows(row, context), row)
        stream = row.numerator.stream
        if stream not in RUN_STREAMS and stream not in ("facts", "asset.results"):
            raise ValueError(f"{label}: stream {stream} is not available in this release")
        if row.rule_kind == "intensity" and row.denominator.column != settings.area_basis:
            raise ValueError(f"{label}: intensity denominator must be the area basis "
                             f"{settings.area_basis}, not {row.denominator.column}")
        factor = _factor(row, settings)
        if (stream == "facts" or row.rule_kind == "intensity") and facts is None:
            raise MissingInput("no facts source in settings")
        if stream == "facts" and facts.areas_only:
            raise MissingInput("reference areas carry areas only; envelope facts need building_facts.csv")
        if stream in RUN_STREAMS and not runs:
            raise MissingInput("no energy_runs in settings")
        if stream == "asset.results":
            return _computed(derived.asset_rows(row, context), row)
    except MissingInput as missing:
        return "missing_stream", str(missing), []
    if stream == "facts":
        records = _facts_rows(row, facts, factor)
    else:
        records = [record for run in runs for record in _run_rows(row, run, facts, settings, factor)]
    return _computed(records, row)


def _computed(records: list[dict], row: CatalogueRow):
    if not records:
        reference = row.numerator if row.numerator is not None else row.rule_kind
        return "missing_stream", f"no rows in {reference} for the selected sources", []
    return "computed", "", records


def _check_sources(facts: Facts | None, runs: list[EnergyRun], settings: Settings) -> None:
    if facts is None:
        return
    for run in runs:
        if facts.areas_only:
            missing = set(run.annual.building_id) - set(facts.area(settings.area_basis).index)
            if missing:
                raise ValueError(f"run {run.run_id}: no reference area for buildings {sorted(missing)}")
            continue
        run_geometry = run.manifest.get("input_hashes", {}).get("geometry")
        if not run_geometry or run_geometry != facts.geometry_hash:
            raise ValueError(f"run {run.run_id}: geometry input differs from the one the facts were made from; "
                             "write the facts from the same project configuration")
        missing = set(run.annual.building_id) - set(facts.area(settings.area_basis).index)
        if missing:
            raise ValueError(f"run {run.run_id}: no {settings.area_basis} in the facts for buildings {sorted(missing)}")


def _format(value) -> str:
    value = float(value)
    return "" if np.isnan(value) else repr(value)


def calculate(settings_path: str | Path) -> tuple[Settings, list[CatalogueRow], pd.DataFrame, pd.DataFrame, dict]:
    """Compute without writing: (settings, catalogue, kpis, coverage, source hashes)."""
    settings = load_settings(settings_path)
    catalogue = load_catalogue(settings.catalogue)
    hashes = {str(settings.path): sha256(settings.path), str(settings.catalogue): sha256(settings.catalogue)}
    facts = read_facts(settings.facts, settings.area_basis) if settings.facts is not None else None
    if settings.reference_areas is not None:
        facts = facts_with_reference_areas(facts, read_reference_areas(settings.reference_areas),
                                           settings.reference_areas, settings.area_basis)
    if facts is not None:
        hashes.update(facts.hashes)
    runs = [read_energy_run(selection) for selection in settings.energy_runs]
    for run in runs:
        hashes.update(run.hashes)
    _check_sources(facts, runs, settings)
    context = derived.Context(settings, catalogue, facts, runs)
    for baseline, alternative in settings.pairs:
        derived.check_pair(context.run(baseline), context.run(alternative))
    if settings.recorded is not None:
        context.recorded = read_recorded(settings.recorded)
        derived.check_recorded(context.recorded, catalogue)
        hashes[str(settings.recorded)] = sha256(settings.recorded)
    if settings.targets is not None:
        context.targets = read_targets(settings.targets)
        derived.check_targets(context.targets, catalogue)
        hashes[str(settings.targets)] = sha256(settings.targets)
    if settings.assessment is not None:
        context.assessment = read_assessment(settings.assessment)
        hashes.update(context.assessment.hashes)
    if settings.inverse_runs:
        from .inverse import check_links, read_inverse_run
        context.inverse_runs = {selection.run_id: read_inverse_run(selection) for selection in settings.inverse_runs}
        check_links(context.inverse_runs)
        for run in context.inverse_runs.values():
            hashes.update(run.hashes)
    if settings.alignments:
        from .alignment import read_alignment
        context.alignments = {selection.run_id: read_alignment(selection) for selection in settings.alignments}
        for alignment in context.alignments.values():
            hashes.update(alignment.hashes)
    if settings.sensors is not None and settings.comfort.enabled:
        from .comfort import read_sensors
        series, sensor_hashes, flags = read_sensors(settings.sensors)
        context.sensors = (series, flags)
        hashes.update(sensor_hashes)
    records, coverage = [], {}
    for row in catalogue:
        if row.rule_kind == "compliance" and row.status == "active":
            continue  # evaluated below, once every condition KPI exists
        outcome, reason, rows = evaluate(row, settings, facts, runs, context)
        coverage[row.key] = dict(kpi_id=row.kpi_id, variant=row.variant, outcome=outcome, reason=reason)
        records.extend(rows)
    for row in catalogue:
        if row.rule_kind != "compliance" or row.status != "active":
            continue
        if not settings.selected(row.kpi_id, row.variant):
            outcome, reason, rows = "not_selected", "not in settings.select", []
        else:
            try:
                outcome, reason, rows = _computed(derived.compliance_rows(row, records, context), row)
            except MissingInput as missing:
                outcome, reason, rows = "missing_stream", str(missing), []
        coverage[row.key] = dict(kpi_id=row.kpi_id, variant=row.variant, outcome=outcome, reason=reason)
        records.extend(rows)
    kpis = pd.DataFrame(records, columns=list(KPI_COLUMNS))
    finite = kpis.value.astype(float)
    if np.isinf(finite).any():
        raise ValueError("non-finite KPI value; check source magnitudes and areas")
    kpis = derived.join_targets(kpis, context.targets)
    hashes.update(context.extra_hashes)
    if context.extra_details:
        hashes["__details__"] = context.extra_details
    ordered = [coverage[row.key] for row in catalogue]
    return settings, catalogue, kpis, pd.DataFrame(ordered, columns=list(COVERAGE_COLUMNS)), hashes


def run_kpis(settings_path: str | Path, output: str | Path, command: list[str] | None = None) -> Path:
    """Compute and write the KPI tables into a new directory."""
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    settings, catalogue, kpis, coverage, hashes = calculate(settings_path)
    details = hashes.pop("__details__", {})
    if any(sha256(Path(path)) != digest for path, digest in hashes.items()):
        raise ValueError("KPI sources changed while they were read")
    output.mkdir(parents=True)
    kpis.assign(value=kpis.value.map(_format)).to_csv(output / "kpis.csv", index=False)
    coverage.to_csv(output / "coverage.csv", index=False)
    (output / "settings.json").write_text(json.dumps(settings.data, indent=2) + "\n", encoding="utf-8")
    package = Path(__file__).parent
    record = dict(
        schema_version="1.0", status="complete", tool="dt-kpi", version=__version__,
        timestamp_utc=datetime.now(timezone.utc).isoformat(), command=command, settings_id=settings.settings_id,
        area_basis=settings.area_basis, catalogue=str(settings.catalogue), source_hashes=hashes,
        code_hashes={path.name: sha256(path) for path in sorted(package.glob("*.py"))},
        rows=len(kpis), coverage_outcomes=coverage.outcome.value_counts().sort_index().to_dict(), details=details,
        conventions=dict(
            portfolio="sum of numerators / sum of denominators over the buildings of a run and year",
            zero_denominator="blank value, status undefined_zero_denominator",
            annual="sum of twelve monthly rows per building-year; incomplete years rejected",
            missing_data="rejected; never replaced by zeros",
        ),
        output_hashes={path.name: sha256(path) for path in sorted(output.iterdir()) if path.is_file()},
    )
    (output / "postprocessing.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return output
