"""B7: the calibration card of a bridge run (``calibration_card.json`` and ``calibration_card.md``).

The card collects, from the files of the run, what a reviewer needs on one page: the data situation,
the parameters and their joint region, the lumped values, the uncertainty budget, the checks, the
holdout, the reference-year band and the cross-check. Every number is copied from the file named next
to it; the card computes nothing new.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from . import extract as ex

CARD_JSON = "calibration_card.json"
CARD_MD = "calibration_card.md"


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _rel(output: Path, path: Path) -> str:
    return Path(path).relative_to(output).as_posix()


def build(config: dict, output: Path, holdout: dict, frozen_reproduces: bool) -> dict:
    folder = output / "bridge"
    estimate = _read(folder / "estimate.json")
    checks = _read(folder / "checks.json") or []
    periods = _read(folder / "periods.json")
    reference = _read(folder / "reference_annual.json")
    check = _read(folder / "reference_check.json")
    holdout_band = _read(folder / "holdout_band.json") or dict(status="not_available")
    consistency = _read(folder / "consistency.json")
    rows = pd.read_csv(folder / "rows.csv", dtype={"period": str})
    names = [item["name"] for item in config["parameters"]]
    main_id = next(iter(config["series"]))
    coefficient = estimate.get("method") == "coefficient_bridge"
    files = dict(estimate="bridge/estimate.json", checks="bridge/checks.json", rows="bridge/rows.csv",
                 holdout_band="bridge/holdout_band.json",
                 periods="bridge/periods.json", lumped="bridge/lumped.json",
                 reference_annual="bridge/reference_annual.json", reference_monthly="bridge/reference_monthly.csv",
                 reference_check="bridge/reference_check.json", holdout="holdout.json", manifest="manifest.json")
    if consistency is not None:
        files["consistency"] = "bridge/consistency.json"
    if (folder / "model_form.csv").is_file():
        files["model_form"] = "bridge/model_form.csv"
    if (folder / "estimate_data_only.json").is_file():
        files["data_only_estimate"] = "bridge/estimate_data_only.json"

    # ---- data situation ----
    groups = {}
    for name in names:
        groups.setdefault(ex.GROUPS[name], []).append(name)
    excluded = [dict(series_id=r.series_id, period=r.period, reason=r.reason)
                for r in rows.itertuples() if r.reason != "used"]
    data = dict(
        reference=dict(epw=periods["reference_epw"], year=periods["reference_year"]),
        periods=[dict(year=p["year"], weather=p["kind"], source=p["source"],
                      approximation="shifted reference EPW (monthly means)" if p["kind"] == "monthly_mean" else None)
                 for p in periods["periods"]],
        series={sid: dict(column=c) for sid, c in estimate_series(config, folder).items()},
        months_used=int((rows.reason == "used").sum()),
        rows_by_reason={str(k): int(v) for k, v in rows.reason.value_counts().items()},
        months_not_used=excluded, groups=groups,
        weighting=None if coefficient else estimate.get("weighting"),
        source=dict(rows=files["rows"], periods=files["periods"]))

    # ---- parameters ----
    parameters = []
    posterior = {} if coefficient else (estimate.get("priors") or {}).get("posterior", {})
    for item in config["parameters"]:
        name = item["name"]
        entry = dict(name=name, group=ex.GROUPS[name], low=item["low"], high=item["high"], start=item["start"],
                     prior=item.get("prior"), estimate=estimate["estimate"][name])
        if not coefficient:
            entry.update(standard_error=estimate["standard_error"][name], marginal_95=estimate["marginal_95"][name],
                         shrinkage=(posterior.get(name) or {}).get("shrinkage"),
                         data_informed=(posterior.get(name) or {}).get("data_informed", True))
        parameters.append(entry)
    joint = None
    if not coefficient:
        joint = dict(half_axes=estimate["joint_95"]["half_axes"], directions=estimate["joint_95"]["directions"],
                     correlation=estimate["correlation"], definition=estimate["joint_95"]["definition"],
                     dof=estimate["dof"], condition_number=estimate["condition_number"],
                     covariance_method=estimate.get("covariance_method"))

    # ---- uncertainty budget (annual meter energy of the main series, reference year) ----
    annual = reference["annual"][main_id]
    useful = reference["annual"]["useful_heating_kWh"]
    efficiency = reference["method"]["meter_efficiency"]
    model_form = reference["model_form"]
    indicator = (model_form.get("indicator_kWh") or {}).get(main_id)
    partial = [r for r in excluded if r["reason"] == "partial_operation"]
    flagged = [c for c in checks if c["code"] == "excluded_month_residual"]
    weather_periods = reference["weather_approximation"]["periods"]
    budget = [
        dict(source="statistical (parameters)", standard_uncertainty_kWh=annual["statistical_sd_kWh"],
             included_in_band=annual["statistical_sd_kWh"] is not None,
             note=reference["method"]["statistical"]),
        dict(source="meter efficiency (Type B)", standard_uncertainty_kWh=annual["meter_efficiency_u_kWh"],
             included_in_band=efficiency["status"] in ("computed", "computed_structural"),
             note={"in_posterior": "heating_generation_scale is calibrated: in the posterior (statistical line)",
                   "efficiency_known": "meter_efficiency_relative_sd = 0: the efficiency is taken as known",
                   "not_computed": "not computed"}.get(efficiency["status"],
                                                       f"relative sd {efficiency['relative_sd']}; useful heat "
                                                       f"u_B = {useful['meter_efficiency_u_kWh']:.6g} kWh")),
        dict(source="weather approximation", standard_uncertainty_kWh=None, included_in_band=False,
             size=weather_periods or None,
             display="none" if not weather_periods else "flagged: shifts up to " + ", ".join(
                 f"{w['max_abs_shift_K']:.3g} K ({w['year']})" for w in weather_periods) + "; not quantified",
             note=reference["weather_approximation"]["note"]),
        dict(source="model form", standard_uncertainty_kWh=None, included_in_band=False,
             size_kWh=indicator, flags=model_form["flags"],
             display=(f"indicator {indicator:,.0f} kWh (consistency shift)" if indicator is not None else
                      "residual checks only") + (f"; flags {', '.join(model_form['flags'])}" if model_form["flags"]
                                                 else ""),
             note=model_form["note"]),
        dict(source="partial-operation months", standard_uncertainty_kWh=None, included_in_band=False,
             size=dict(excluded_months=len(partial), flagged=flagged),
             display=f"{len(partial)} month(s) excluded, {len(flagged)} flagged",
             note="months of partial heating or cooling operation are excluded from the rows (bridge.partial_months);"
                  " a flagged month misses by more than 3 s"),
    ]
    card = dict(
        calibration_id=config["calibration_id"], method="bridge",
        variant="coefficient_bridge" if coefficient else "meter",
        engine=config["engine"], model=config["model"], data=data, parameters=parameters, joint_region=joint,
        lumped_reference_year=reference["lumped"], uncertainty_budget=budget,
        reference=dict(year=reference["reference"]["year"],
                       meter=dict(series_id=main_id, **{k: annual[k] for k in (
                           "value_kWh", "statistical_95_kWh", "meter_efficiency_u_kWh", "combined_u_kWh",
                           "combined_95_kWh")}),
                       useful_heating={k: useful[k] for k in ("value_kWh", "statistical_95_kWh",
                                                              "meter_efficiency_u_kWh", "combined_95_kWh")},
                       band_note=model_form["note"], meter_note=reference["meter_efficiency_note"],
                       cross_check=check),
        consistency=None if consistency is None else dict(
            stop_reason=consistency["stop_reason"], auxiliary_estimate=consistency["auxiliary_estimate"],
            structural_estimate=consistency["structural_estimate"], binding_status=consistency["binding_status"],
            engine_runs=consistency["engine_runs"]),
        checks=[dict(code=c["code"], message=c.get("message")) for c in checks],
        holdout=dict(outcome=holdout["outcome"], reasons=holdout.get("reasons"),
                     months=holdout.get("holdout_months_aligned"), prediction_band=holdout_band["status"],
                     prediction_band_p_value=holdout_band.get("p_value")),
        frozen_run_reproduces_estimate=frozen_reproduces, files=files)
    return card


def estimate_series(config: dict, folder: Path) -> dict:
    table = pd.read_csv(folder / "attribution.csv", dtype={"period_id": str})
    return {sid: str(part.column.iloc[0]) for sid, part in table.groupby("series_id", sort=False)}


def _fmt(value, digits: int = 4) -> str:
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return "–"
        return f"{value:.{digits}g}" if abs(value) < 1e4 else f"{value:,.0f}"
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value):
        return f"{_fmt(value[0], digits)} – {_fmt(value[1], digits)}"
    return str(value)


def _sentence(text: str) -> str:
    """A note written as a clause in the JSON files, shown as a sentence of its own in the card."""
    text = text.strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")


def markdown(card: dict) -> str:
    lines = [f"# Calibration card: {card['calibration_id']}", "",
             f"Method: bridge ({card['variant']}); engine {card['engine']}"
             + (f" {card['model']}" if card["model"] else "") + ".", ""]
    data = card["data"]
    lines += ["## Data", "",
              f"- Reference year: {data['reference']['year']} (`{Path(data['reference']['epw']).name}`).",
              "- Measured periods: " + ", ".join(
                  f"{p['year']} ({p['weather']}{', ' + p['approximation'] if p['approximation'] else ''})"
                  for p in data["periods"]) + ".",
              "- Series: " + ", ".join(f"`{sid}` ({v['column']})" for sid, v in data["series"].items()) + ".",
              f"- Months used: {data['months_used']}; by reason: "
              + ", ".join(f"{k} {v}" for k, v in sorted(data["rows_by_reason"].items())) + ".",
              "- Groups: " + "; ".join(f"{g}: {', '.join(n)}" for g, n in data["groups"].items()) + ".", ""]
    lines += ["## Parameters", "", "| Parameter | Group | Prior | Estimate | Standard error | 95 % interval | Shrinkage |",
              "|---|---|---|---|---|---|---|"]
    for p in card["parameters"]:
        prior = f"{_fmt(p['prior']['mean'])} ± {_fmt(p['prior']['sd'])}" if p.get("prior") else "–"
        lines.append(f"| `{p['name']}` | {p['group']} | {prior} | {_fmt(p['estimate'])} | "
                     f"{_fmt(p.get('standard_error'))} | {_fmt(p.get('marginal_95'))} | {_fmt(p.get('shrinkage'))} |")
    lines.append("")
    if card["joint_region"]:
        joint = card["joint_region"]
        lines += [f"Joint 95 % region: half-axes {', '.join(_fmt(v) for v in joint['half_axes'])}; "
                  f"{joint['dof']} degrees of freedom; condition number {_fmt(joint['condition_number'])}; "
                  f"covariance {joint.get('covariance_method') or 'model'}.", ""]
    lines += ["## Lumped values on the reference year", "",
              "| Quantity | Value | Statistical 95 % | Meter efficiency u (1 sd) |",
              "|---|---|---|---|"]
    for key, entry in card["lumped_reference_year"].items():
        lines.append(f"| {key} | {_fmt(entry.get('value'))} | {_fmt(entry.get('statistical_95'))} | "
                     f"{_fmt(entry.get('meter_efficiency_u'))} |")
    ref = card["reference"]
    lines += ["", "## Reference-year result", "",
              "| Quantity | Value (kWh) | Statistical 95 % | Meter efficiency u (1 sd) | Combined 95 % |",
              "|---|---|---|---|---|",
              f"| Meter `{ref['meter']['series_id']}` | {_fmt(ref['meter']['value_kWh'])} | "
              f"{_fmt(ref['meter']['statistical_95_kWh'])} | {_fmt(ref['meter']['meter_efficiency_u_kWh'])} | "
              f"{_fmt(ref['meter']['combined_95_kWh'])} |",
              f"| Useful heating | {_fmt(ref['useful_heating']['value_kWh'])} | "
              f"{_fmt(ref['useful_heating']['statistical_95_kWh'])} | "
              f"{_fmt(ref['useful_heating']['meter_efficiency_u_kWh'])} | {_fmt(ref['useful_heating']['combined_95_kWh'])} |",
              "", f"> {ref['band_note']}", "", f"> {ref['meter_note']}", ""]
    cross = ref["cross_check"]
    if cross["status"] == "not_requested":
        lines += ["Cross-check with the inverse model: not requested.", ""]
    else:
        lines += [f"Cross-check with the inverse model: **{cross['status']}**"
                  + (f" (difference {_fmt(cross.get('difference_kWh'))} kWh, limit {_fmt(cross.get('limit_kWh'))} kWh)"
                     if "difference_kWh" in cross else f" ({cross.get('reason')})") + "."
                  + (f" {_sentence(cross['inverse_sd_note'])}" if cross.get("inverse_sd_note") else ""), ""]
    lines += ["## Uncertainty budget (annual meter energy, reference year)", "",
              "| Source | Standard uncertainty (kWh) or size | In the band | Note |", "|---|---|---|---|"]
    for line in card["uncertainty_budget"]:
        value = _fmt(line["standard_uncertainty_kWh"]) if line["standard_uncertainty_kWh"] is not None else             line.get("display", "not quantified")
        lines.append(f"| {line['source']} | {value} | {_fmt(line['included_in_band'])} | {line['note']} |")
    lines.append("")
    if card["consistency"]:
        c = card["consistency"]
        lines += ["## Consistency step (B4)", "",
                  f"Auxiliary {c['auxiliary_estimate']} → structural {c['structural_estimate']}; "
                  f"{c['stop_reason']}, binding {c['binding_status']}, {c['engine_runs']} engine runs.", ""]
    lines += ["## Checks and holdout", ""]
    lines += [f"- `{c['code']}`: {c['message']}" for c in card["checks"]] or ["- No warnings."]
    lines += [f"- Holdout: **{card['holdout']['outcome']}** ({', '.join(card['holdout']['months'] or [])})"
              + (f"; {'; '.join(card['holdout']['reasons'])}" if card["holdout"].get("reasons") else "") + ".",
              f"- Holdout against the 95 % prediction band: **{card['holdout']['prediction_band']}**"
              + (f" (p = {_fmt(card['holdout']['prediction_band_p_value'])})"
                 if card["holdout"].get("prediction_band_p_value") is not None else "") + ".",
              f"- Frozen run reproduces the estimate: {_fmt(card['frozen_run_reproduces_estimate'])}.", ""]
    lines += ["## Files", ""] + [f"- {k}: `{v}`" for k, v in card["files"].items()] + [""]
    return "\n".join(lines)


def write_card(config: dict, output: Path, holdout: dict, frozen_reproduces: bool) -> list[str]:
    card = build(config, output, holdout, frozen_reproduces)
    (output / CARD_JSON).write_text(json.dumps(card, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
    (output / CARD_MD).write_text(markdown(card), encoding="utf-8", newline="\n")
    return [CARD_JSON, CARD_MD]
