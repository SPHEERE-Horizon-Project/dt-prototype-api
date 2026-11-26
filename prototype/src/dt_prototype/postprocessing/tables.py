"""Layout of the KPI result rows, shared by the engine and the derived rules."""
from __future__ import annotations

import re

KPI_COLUMNS = ("kpi_id", "variant", "scope", "building_id", "zone_id", "scenario_id", "sample_id", "basis",
               "model", "representation", "resolution", "period", "boundary_id", "value", "unit", "coverage",
               "status", "target_comparator", "target_value", "target_value_high", "target_met",
               "source_run_id", "baseline_run_id")
COVERAGE_COLUMNS = ("kpi_id", "variant", "outcome", "reason")
OUTCOMES = ("computed", "missing_stream", "not_selected", "future_release", "deferred", "recorded_missing", "failed")
CURRENCY = "{currency}"


class MissingInput(Exception):
    """A selected KPI cannot be computed because a source or setting is absent."""


def record(row, scope, unit, value, status, **identity) -> dict:
    """One KPI row; identity fields not given are blank."""
    entry = dict(kpi_id=row.kpi_id, variant=row.variant, scope=scope, building_id="", zone_id="", scenario_id="",
                 sample_id="", basis=row.basis, model="", representation="", resolution="", period="",
                 boundary_id=row.params.get("boundary_id", ""), value=value, unit=unit, coverage=1.0,
                 status=status, target_comparator="", target_value="", target_value_high="", target_met="",
                 source_run_id="", baseline_run_id="")
    entry.update(identity)
    return entry


def unit_of(row, currency: str | None) -> str:
    """The row unit with ``{currency}`` replaced by the source currency."""
    if CURRENCY not in row.unit:
        return row.unit
    if currency is None:
        raise ValueError(f"{row.kpi_id}:{row.variant}: unit needs a currency but the source has none")
    return row.unit.replace(CURRENCY, currency)


def unit_matches(template: str, unit: str) -> bool:
    """Whether a supplied unit fits a catalogue unit; ``{currency}`` stands for a three-letter code."""
    if CURRENCY not in template:
        return unit == template
    pattern = re.escape(template).replace(re.escape(CURRENCY), "[A-Z]{3}")
    return re.fullmatch(pattern, unit) is not None
