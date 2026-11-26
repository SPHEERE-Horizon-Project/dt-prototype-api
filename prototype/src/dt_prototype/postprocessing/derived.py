"""Rules that combine sources: paired runs, assets, recorded values, E12, compliance, targets.

Paired rows (``delta``, ``payback``) compare a baseline and an alternative run
named in ``sources.pairs``. The pair must have the same sample, buildings,
years, model, representation and resolution, the same thermal boundary and
excluded services, and the same weather file; savings are baseline minus
alternative, as in ``scripts/postprocess_energy.py``.

E12, renewable energy share, two methods selected in ``renewable_share.methods``:

- ``on_site_share`` = (PV self-consumed + solar thermal used) / (imported
  carrier energy + PV self-consumed + solar thermal used).
- ``iso52000_rer`` = E_P,ren / (E_P,ren + E_P,nren) after EN ISO 52000-1:
  E_P,ren = imported renewable primary energy + PV self-consumed + solar
  thermal used + ambient heat (on-site terms with primary factor 1);
  E_P,nren = imported non-renewable primary energy. Ambient heat is the
  positive part of (generator output - delivered energy) of heating and DHW
  service rows whose technology is listed in
  ``renewable_share.ambient_heat_technologies``; cooling is not counted.
  Exported energy is not credited (k_exp = 0). With an empty technology list
  the value is computed without ambient heat and carries the status
  ``no_ambient_heat_declared``.

Compliance rows (nZEB and ZEmB levels) are 1 when every condition KPI meets
its threshold and 0 otherwise. The thresholds are rows of ``targets.csv``
keyed by the compliance row's ``kpi_id`` and the variant
``<compliance variant>:<condition KPI>:<condition variant>``. A condition
without a value or without a threshold makes the level 0 with a status that
says which.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import rules
from .catalogue import CatalogueRow, StreamRef
from .settings import Settings
from .streams import IDENTITY, AssetResults, EnergyRun, Facts
from .tables import MissingInput, record, unit_matches, unit_of

HEAT_SERVICES = ("zone_heating", "ahu_heating", "dhw")
ASSET_MISSING = "asset_result_missing"
NO_AMBIENT = "no_ambient_heat_declared"


@dataclass
class Context:
    settings: Settings
    catalogue: list
    facts: Facts | None
    runs: list
    assessment: AssetResults | None = None
    recorded: pd.DataFrame | None = None
    targets: pd.DataFrame | None = None
    sensors: tuple | None = None  # (series per (building, zone), zones without radiant temperature)
    extra_hashes: dict = field(default_factory=dict)  # files read while evaluating rows
    inverse_runs: dict = field(default_factory=dict)  # run_id -> inverse.InverseRun
    alignments: dict = field(default_factory=dict)  # run_id -> alignment.Alignment
    extra_details: dict = field(default_factory=dict)  # intermediate values written to postprocessing.json

    @property
    def mv(self):
        return self.settings.mv
    _outdoor: dict = field(default_factory=dict)

    @property
    def comfort(self):
        return self.settings.comfort

    def run(self, run_id: str) -> EnergyRun:
        return next(run for run in self.runs if run.run_id == run_id)

    def outdoor_temperature(self, run) -> pd.Series:
        """Outdoor air temperature of a run's weather file (comfort.weather_epw, hash-checked)."""
        path = self.comfort.weather_epw
        if path is None:
            raise MissingInput("comfort.weather_epw is needed for the EN 16798-1 adaptive categories")
        key = (str(path), run.run_id)
        if key not in self._outdoor:
            from dt_prototype.common.preprocessing.weather import process_epw
            from .streams import sha256
            digest = sha256(path)
            if digest != run.manifest.get("input_hashes", {}).get("weather_epw"):
                raise ValueError(f"comfort.weather_epw is not the weather file of run {run.run_id}")
            inputs = run.manifest.get("configuration", {}).get("inputs", {})
            weather = process_epw(path, year=inputs["calendar_year"], time_steps_per_hour=inputs["time_steps_per_hour"],
                                  azimuth_subdivisions=inputs.get("azimuth_subdivisions", 8))
            self.extra_hashes[str(path)] = digest
            self._outdoor[key] = weather.df["temp_air"]
        return self._outdoor[key]


def _filter(frame: pd.DataFrame, reference, label: str) -> pd.DataFrame:
    for key, values in reference.filters:
        if key not in frame:
            raise ValueError(f"{label}: filter column {key!r} is not in stream {reference.stream}")
        frame = frame[frame[key].isin(values)]
    if reference.column not in frame:
        raise ValueError(f"{label}: column {reference.column!r} is not in stream {reference.stream}")
    return frame


def _identity(run: EnergyRun) -> dict:
    selection = run.selection
    return dict(scenario_id=selection.scenario_id, sample_id=selection.sample_id, source_run_id=selection.run_id)


# --- pairs ---------------------------------------------------------------------

def check_pair(baseline: EnergyRun, alternative: EnergyRun) -> None:
    """Reject pairs that do not describe the same buildings under the same conditions."""
    label = f"pair {baseline.run_id} -> {alternative.run_id}"
    if baseline.selection.sample_id != alternative.selection.sample_id:
        raise ValueError(f"{label}: paired scenarios must use the same sample_id")
    for key in ("thermal_boundary", "excluded_services"):
        if key not in baseline.manifest or baseline.manifest.get(key) != alternative.manifest.get(key):
            raise ValueError(f"{label}: {key} differs or is missing")
    weather = [run.manifest.get("input_hashes", {}).get("weather_epw") for run in (baseline, alternative)]
    if not weather[0] or weather[0] != weather[1]:
        raise ValueError(f"{label}: paired runs need the same weather file; no normalisation is applied")
    keys = [set(map(tuple, run.annual[IDENTITY].to_numpy())) for run in (baseline, alternative)]
    if keys[0] != keys[1]:
        raise ValueError(f"{label}: savings need identical buildings, years, model, representation and resolution")


def _paired(row: CatalogueRow, ctx: Context, baseline: EnergyRun, alternative: EnergyRun, column: str):
    label = f"{row.kpi_id}:{row.variant}"
    reference = StreamRef("energy.annual", column)
    left = _filter(baseline.annual, reference, label)
    right = _filter(alternative.annual, reference, label)
    left = left.set_index(IDENTITY)[column].sort_index()
    right = right.set_index(IDENTITY)[column].sort_index()
    return left, right.reindex(left.index)


def delta_rows(row: CatalogueRow, ctx: Context) -> list[dict]:
    if not ctx.settings.pairs:
        raise MissingInput("no pairs in settings")
    output, unit, records = row.params["output"], row.unit, []
    for base_id, alt_id in ctx.settings.pairs:
        baseline, alternative = ctx.run(base_id), ctx.run(alt_id)
        before, after = _paired(row, ctx, baseline, alternative, row.numerator.column)
        identity = dict(**_identity(alternative), baseline_run_id=baseline.run_id)
        values, statuses = rules.delta(before, after, output)
        for key, value, status in zip(before.index, values, statuses):
            building, model, representation, resolution, year = key
            records.append(record(row, "building", unit, value, status, building_id=building, model=model,
                                  representation=representation, resolution=resolution, period=year, **identity))
        frame = pd.DataFrame({"before": before, "after": after}).reset_index()
        for year, part in frame.groupby("year", sort=True):
            values, statuses = rules.delta([part.before.sum()], [part.after.sum()], output)
            records.append(record(row, "portfolio", unit, values[0], statuses[0], model=part.model.iloc[0],
                                  representation="|".join(sorted(part.representation.unique())),
                                  resolution=part.resolution.iloc[0], period=year, **identity))
    return records


# --- assets --------------------------------------------------------------------

def asset_values(reference, ctx: Context, label: str) -> pd.DataFrame:
    """Per building: summed value, mass, study period, currency and status of matching asset rows."""
    if ctx.assessment is None:
        raise MissingInput("no assessment in settings")
    frame = _filter(ctx.assessment.frame, reference, label)
    frame = frame[frame.status != "not_applicable"]
    if frame.empty:
        raise MissingInput(f"no assessment rows match {reference}")
    rows = []
    for building, group in frame.groupby("building_id", sort=True):
        periods = group.study_period_years.dropna().unique()
        currencies = sorted(set(group.currency) - {""})
        if len(periods) > 1 or len(currencies) > 1:
            raise ValueError(f"{label}: building {building} mixes study periods or currencies")
        complete = group.status.eq("complete").all()
        rows.append(dict(building_id=building, value=float(group.value.sum()) if complete else np.nan,
                         mass_kg=float(group.mass_kg.sum()) if group.mass_kg.notna().any() else np.nan,
                         study_period_years=float(periods[0]) if len(periods) else np.nan,
                         currency=currencies[0] if currencies else None,
                         status=rules.COMPLETE if complete else ASSET_MISSING))
    return pd.DataFrame(rows)


def asset_rows(row: CatalogueRow, ctx: Context) -> list[dict]:
    label = f"{row.kpi_id}:{row.variant}"
    values = asset_values(row.numerator, ctx, label)
    currencies = {c for c in values.currency if c}
    unit = unit_of(row, next(iter(currencies)) if len(currencies) == 1 else None)
    if row.params.get("annualise") == "study_period":
        if values.study_period_years.isna().any() or (values.study_period_years <= 0).any():
            raise ValueError(f"{label}: annualising needs a positive study period for every building")
        values = values.assign(value=values.value / values.study_period_years)
    area = None
    if row.rule_kind == "intensity":
        area = ctx.facts.area(ctx.settings.area_basis)
        missing = sorted(set(values.building_id) - set(area.index))
        if missing:
            raise ValueError(f"{label}: no {ctx.settings.area_basis} in the facts for buildings {missing}")
        values = values.assign(area=values.building_id.map(area))
    selection = ctx.assessment.selection
    identity = dict(scenario_id=selection.scenario_id, source_run_id=selection.assessment_id, resolution="static")
    operation = row.params.get("add_operation")
    if operation is not None:
        return _with_operation(row, ctx, values, operation, unit, label)
    records = []
    for item in values.to_dict("records"):
        if item["status"] != rules.COMPLETE:
            records.append(record(row, "building", unit, np.nan, item["status"], building_id=item["building_id"],
                                  **identity))
            continue
        if area is not None:
            value, status = rules.intensity([item["value"]], [item["area"]], row.factor)
        else:
            value, status = rules.scaled([item["value"]], row.factor)
        records.append(record(row, "building", unit, value[0], status[0], building_id=item["building_id"],
                              **identity))
    if "portfolio" in row.scopes:
        if (values.status != rules.COMPLETE).any():
            records.append(record(row, "portfolio", unit, np.nan, ASSET_MISSING, **identity))
        elif area is not None:
            value, status = rules.intensity([values.value.sum()], [values.area.sum()], row.factor)
            records.append(record(row, "portfolio", unit, value[0], status[0], **identity))
        elif "weight" in row.params:
            weight = values[row.params["weight"]]
            if weight.isna().any() or (weight <= 0).any():
                raise ValueError(f"{label}: weight {row.params['weight']} must be positive for every building")
            value, status = rules.ratio([(values.value * weight).sum()], [weight.sum()], row.factor)
            records.append(record(row, "portfolio", unit, value[0], status[0], **identity))
        else:
            value, status = rules.scaled([values.value.sum()], row.factor)
            records.append(record(row, "portfolio", unit, value[0], status[0], **identity))
    return records


def _with_operation(row, ctx, values, column, unit, label) -> list[dict]:
    """Annualised asset value per m2 plus the annual operation of one energy run per m2 (C2)."""
    run_id = ctx.assessment.selection.operation_run
    if run_id is None:
        raise MissingInput("sources.assessment.operation_run is not set")
    run = ctx.run(run_id)
    annual = run.annual
    if column not in annual:
        raise ValueError(f"{label}: column {column!r} is not in energy.annual")
    joined = annual.merge(values, on="building_id", how="inner", validate="many_to_one")
    if set(joined.building_id) != set(values.building_id):
        raise ValueError(f"{label}: operation run {run_id} lacks buildings of the assessment")
    identity = dict(**_identity(run))
    records = []
    for item in joined.to_dict("records"):
        if item["status"] != rules.COMPLETE:
            value, status = np.nan, item["status"]
        else:
            numbers, statuses = rules.intensity([item["value"] + item[column]], [item["area"]], row.factor)
            value, status = numbers[0], statuses[0]
        records.append(record(row, "building", unit, value, status, building_id=item["building_id"],
                              model=item["model"], representation=item["representation"],
                              resolution=item["resolution"], period=item["year"], **identity))
    if "portfolio" in row.scopes:
        for year, part in joined.groupby("year", sort=True):
            if (part.status != rules.COMPLETE).any():
                value, status = np.nan, ASSET_MISSING
            else:
                numbers, statuses = rules.intensity([(part.value + part[column]).sum()], [part.area.sum()],
                                                    row.factor)
                value, status = numbers[0], statuses[0]
            records.append(record(row, "portfolio", unit, value, status, model=part.model.iloc[0],
                                  representation="|".join(sorted(part.representation.unique())),
                                  resolution=part.resolution.iloc[0], period=year, **identity))
    return records


def payback_rows(row: CatalogueRow, ctx: Context) -> list[dict]:
    label = f"{row.kpi_id}:{row.variant}"
    investment = asset_values(row.numerator, ctx, label)
    scenario = ctx.assessment.selection.scenario_id
    pairs = [(b, a) for b, a in ctx.settings.pairs if ctx.run(a).selection.scenario_id == scenario]
    if not pairs:
        raise MissingInput(f"no pair whose alternative has the assessment scenario {scenario!r}")
    records = []
    for base_id, alt_id in pairs:
        baseline, alternative = ctx.run(base_id), ctx.run(alt_id)
        before, after = _paired(row, ctx, baseline, alternative, row.denominator.column)
        saving = (before - after).rename("saving").reset_index()
        joined = saving.merge(investment, on="building_id", how="inner", validate="many_to_one")
        identity = dict(**_identity(alternative), baseline_run_id=baseline.run_id)
        for item in joined.to_dict("records"):
            if item["status"] != rules.COMPLETE:
                value, status = np.nan, item["status"]
            else:
                numbers, statuses = rules.payback([item["value"]], [item["saving"]])
                value, status = numbers[0], statuses[0]
            records.append(record(row, "building", row.unit, value, status, building_id=item["building_id"],
                                  model=item["model"], representation=item["representation"],
                                  resolution=item["resolution"], period=item["year"], **identity))
        for year, part in joined.groupby("year", sort=True):
            if (part.status != rules.COMPLETE).any():
                value, status = np.nan, ASSET_MISSING
            else:
                numbers, statuses = rules.payback([part.value.sum()], [part.saving.sum()])
                value, status = numbers[0], statuses[0]
            records.append(record(row, "portfolio", row.unit, value, status, model=part.model.iloc[0],
                                  representation="|".join(sorted(part.representation.unique())),
                                  resolution=part.resolution.iloc[0], period=year, **identity))
    return records


# --- E12 -----------------------------------------------------------------------

_E12_COLUMNS = ("pv_self_consumed_kWh", "solar_thermal_used_kWh", "total_imported_carrier_kWh",
                "import_primary_renewable_kWh", "import_primary_nonrenewable_kWh")


def renewable_rows(row: CatalogueRow, ctx: Context) -> list[dict]:
    label = f"{row.kpi_id}:{row.variant}"
    if not ctx.runs:
        raise MissingInput("no energy_runs in settings")
    method, technologies = row.params["method"], set(ctx.settings.ambient_heat_technologies)
    records = []
    for run in ctx.runs:
        missing = set(_E12_COLUMNS) - set(run.annual)
        if missing:
            raise ValueError(f"{label}: energy.annual lacks {sorted(missing)}")
        frame = run.annual[IDENTITY + list(_E12_COLUMNS)].copy()
        heat = run.service[run.service.service.isin(HEAT_SERVICES) & run.service.technology.isin(technologies)]
        heat = heat.assign(ambient=rules.ambient_heat(heat.generator_output_kWh, heat.delivered_kWh))
        ambient = heat.groupby(IDENTITY)["ambient"].sum()
        frame["ambient"] = frame.set_index(IDENTITY).index.map(ambient).fillna(0.0).to_numpy()

        def compute(part):
            if method == "on_site_share":
                return rules.on_site_share(part.pv_self_consumed_kWh, part.solar_thermal_used_kWh,
                                           part.total_imported_carrier_kWh)
            return rules.iso52000_rer(part.import_primary_renewable_kWh, part.import_primary_nonrenewable_kWh,
                                      part.pv_self_consumed_kWh, part.solar_thermal_used_kWh, part.ambient)

        def status_of(status, resolution):
            notes = [] if status == rules.COMPLETE else [status]
            if method == "iso52000_rer" and not technologies:
                notes.append(NO_AMBIENT)
            if resolution == "monthly" and status == rules.COMPLETE:
                notes.append("assumed_monthly_factor")
            return ";".join(notes) or rules.COMPLETE

        identity = _identity(run)
        values, statuses = compute(frame)
        for item, value, status in zip(frame.to_dict("records"), values, statuses):
            records.append(record(row, "building", row.unit, value, status_of(status, item["resolution"]),
                                  building_id=item["building_id"], model=item["model"],
                                  representation=item["representation"], resolution=item["resolution"],
                                  period=item["year"], **identity))
        for year, part in frame.groupby("year", sort=True):
            totals = part[list(_E12_COLUMNS) + ["ambient"]].sum().to_frame().T
            values, statuses = compute(totals)
            resolution = part.resolution.iloc[0]
            records.append(record(row, "portfolio", row.unit, values[0], status_of(statuses[0], resolution),
                                  model=part.model.iloc[0],
                                  representation="|".join(sorted(part.representation.unique())),
                                  resolution=resolution, period=year, **identity))
    return records


# --- recorded values -------------------------------------------------------------

def check_recorded(recorded: pd.DataFrame, catalogue: list) -> None:
    """Every recorded row names an active recorded catalogue row in its unit."""
    rows = {row.key: row for row in catalogue}
    for item in recorded.itertuples():
        row = rows.get((item.kpi_id, item.variant))
        if row is None or row.rule_kind != "recorded":
            raise ValueError(f"recorded KPIs: {item.kpi_id}:{item.variant} is not a recorded catalogue row")
        if not unit_matches(row.unit, item.unit):
            raise ValueError(f"recorded KPIs: {item.kpi_id}:{item.variant} must be in {row.unit}, not {item.unit}")


def recorded_rows(row: CatalogueRow, ctx: Context) -> list[dict]:
    if ctx.recorded is None:
        raise MissingInput("no recorded source in settings")
    rows = ctx.recorded[(ctx.recorded.kpi_id == row.kpi_id) & (ctx.recorded.variant == row.variant)]
    return [record(row, "building" if item.building_id else "portfolio", item.unit, item.value, item.status,
                   building_id=item.building_id, scenario_id=item.scenario_id, period=item.period,
                   resolution="recorded", source_run_id="recorded")
            for item in rows.itertuples()]


# --- targets and compliance --------------------------------------------------------

def _threshold(targets: pd.DataFrame | None, kpi_id: str, variant: str, scope: str):
    if targets is None:
        return None
    rows = targets[(targets.kpi_id == kpi_id) & (targets.variant == variant) & targets.scope.isin([scope, "all"])]
    return None if rows.empty else rows.iloc[0]


def compliance_rows(row: CatalogueRow, records: list[dict], ctx: Context) -> list[dict]:
    conditions = row.params["conditions"]
    by_key, identities = {}, {}
    fields = ("scope", "building_id", "source_run_id", "scenario_id", "sample_id", "period")
    for item in records:
        name = f"{item['kpi_id']}:{item['variant']}"
        if name not in conditions:
            continue
        key = tuple(item[f] for f in fields)
        if (name, key) in by_key:
            raise ValueError(f"{row.kpi_id}:{row.variant}: condition {name} has several rows for one building")
        by_key[(name, key)] = item
        identities.setdefault(key, item)
    if not identities:
        raise MissingInput(f"no rows of the condition KPIs {conditions}")
    output = []
    for key, sample in sorted(identities.items()):
        results = []
        for name in conditions:
            item = by_key.get((name, key))
            if item is None or item["value"] is None or not np.isfinite(float(item["value"])):
                results.append("missing")
                continue
            target = _threshold(ctx.targets, row.kpi_id, f"{row.variant}:{name}", sample["scope"])
            if target is None:
                results.append("no_threshold")
                continue
            high = None if pd.isna(target.value_high) else float(target.value_high)
            results.append(rules.target_met(float(item["value"]), target.comparator, float(target.value), high))
        value, status = rules.compliance(results)
        output.append(record(row, sample["scope"], row.unit, value, status,
                             **{f: sample[f] for f in fields if f != "scope"}, model=sample["model"],
                             representation=sample["representation"], resolution=sample["resolution"]))
    return output


def check_targets(targets: pd.DataFrame, catalogue: list) -> None:
    """Each target names a catalogue row (or a compliance condition) in the row's unit."""
    rows = {row.key: row for row in catalogue}
    for item in targets.itertuples():
        row = rows.get((item.kpi_id, item.variant))
        if row is not None:
            unit = row.unit
        else:
            compliance, _, condition = item.variant.partition(":")
            parent = rows.get((item.kpi_id, compliance))
            target_row = rows.get(tuple(condition.split(":", 1))) if condition.count(":") == 1 else None
            if parent is None or parent.rule_kind != "compliance" or condition not in parent.params.get(
                    "conditions", []) or target_row is None:
                raise ValueError(f"targets: {item.kpi_id}:{item.variant} is neither a catalogue row nor a "
                                 "compliance condition")
            unit = target_row.unit
        if not unit_matches(unit, item.unit):
            raise ValueError(f"targets: {item.kpi_id}:{item.variant} must be in {unit}, not {item.unit}")


def join_targets(kpis: pd.DataFrame, targets: pd.DataFrame | None) -> pd.DataFrame:
    """Fill the target columns; ``target_met`` is true, false, or blank for a blank value."""
    if targets is None or kpis.empty:
        return kpis
    kpis = kpis.copy()
    for index, item in kpis.iterrows():
        target = _threshold(targets, item.kpi_id, item.variant, item.scope)
        if target is None:
            continue
        high = None if pd.isna(target.value_high) else float(target.value_high)
        value = item.value
        met = rules.target_met(float(value) if value is not None else np.nan, target.comparator,
                               float(target.value), high)
        kpis.at[index, "target_comparator"] = target.comparator
        kpis.at[index, "target_value"] = repr(float(target.value))
        kpis.at[index, "target_value_high"] = "" if high is None else repr(high)
        kpis.at[index, "target_met"] = "" if met is None else str(met).lower()
    return kpis
