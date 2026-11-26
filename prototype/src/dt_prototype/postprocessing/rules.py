"""Pure KPI rules. No file access; inputs are arrays already aligned row by row.

Every rule returns ``(values, statuses)``. A value that cannot be defined is
NaN (written as a blank cell) with a status that says why; it is never zero.

``intensity``  factor x numerator / reference area (area > 0 required)
``ratio``      factor x numerator / denominator on the same support
``scaled``     factor x numerator

Portfolio values are formed by the caller as sum(numerator) / sum(denominator)
(or sum(numerator) for ``scaled``) and passed through the same functions, so a
portfolio ratio is never a mean of building ratios.
"""
from __future__ import annotations

import numpy as np

COMPLETE = "complete"
UNDEFINED_ZERO_DENOMINATOR = "undefined_zero_denominator"


def _array(values, label: str) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{label} must be one-dimensional")
    if not np.isfinite(array).all():
        raise ValueError(f"{label} must be finite")
    return array


def _factor(factor) -> float:
    # Zero is allowed: a carbon price of 0 is a valid setting.
    if isinstance(factor, bool) or not np.isfinite(float(factor)) or float(factor) < 0:
        raise ValueError("factor must be a non-negative finite number")
    return float(factor)


def quotient(numerator, denominator, factor=1.0) -> tuple[np.ndarray, np.ndarray]:
    """factor x numerator / denominator; a zero denominator gives NaN and a status."""
    num, den, factor = _array(numerator, "numerator"), _array(denominator, "denominator"), _factor(factor)
    if num.shape != den.shape:
        raise ValueError("numerator and denominator must have the same length")
    if (den < 0).any():
        raise ValueError("denominator must not be negative")
    values = np.full(num.shape, np.nan)
    defined = den > 0
    values[defined] = factor * num[defined] / den[defined]
    statuses = np.where(defined, COMPLETE, UNDEFINED_ZERO_DENOMINATOR).astype(object)
    return values, statuses


def intensity(numerator, area, factor=1.0) -> tuple[np.ndarray, np.ndarray]:
    """factor x numerator per unit reference area; the area must be positive."""
    area = _array(area, "area")
    if (area <= 0).any():
        raise ValueError("reference area must be positive")
    return quotient(numerator, area, factor)


def ratio(numerator, denominator, factor=1.0) -> tuple[np.ndarray, np.ndarray]:
    """factor x numerator / denominator, both from the same rows of one stream."""
    return quotient(numerator, denominator, factor)


def scaled(numerator, factor=1.0) -> tuple[np.ndarray, np.ndarray]:
    """factor x numerator."""
    num, factor = _array(numerator, "numerator"), _factor(factor)
    return factor * num, np.full(num.shape, COMPLETE, dtype=object)


RULES = {"intensity": intensity, "ratio": ratio, "scaled": scaled}


# --- WP3 rules -------------------------------------------------------------

UNDEFINED_ZERO_BASELINE = "undefined_zero_baseline"
NO_PAYBACK = "no_payback"
COMPARATORS = ("<", "<=", ">", ">=", "between")


def delta(baseline, alternative, output: str) -> tuple[np.ndarray, np.ndarray]:
    """Saving of a paired alternative: baseline - alternative, or that as % of the baseline.

    A negative saving is kept (the alternative uses more). A percentage of a
    baseline that is zero or negative is undefined.
    """
    before, after = _array(baseline, "baseline"), _array(alternative, "alternative")
    if before.shape != after.shape:
        raise ValueError("baseline and alternative must have the same length")
    saving = before - after
    if output == "absolute":
        return saving, np.full(saving.shape, COMPLETE, dtype=object)
    if output != "percent":
        raise ValueError("output must be absolute or percent")
    values = np.full(saving.shape, np.nan)
    defined = before > 0
    values[defined] = 100.0 * saving[defined] / before[defined]
    return values, np.where(defined, COMPLETE, UNDEFINED_ZERO_BASELINE).astype(object)


def payback(investment, saving) -> tuple[np.ndarray, np.ndarray]:
    """Simple payback in years: investment / annual saving; no payback when saving <= 0."""
    capex, annual = _array(investment, "investment"), _array(saving, "saving")
    if capex.shape != annual.shape:
        raise ValueError("investment and saving must have the same length")
    if (capex < 0).any():
        raise ValueError("investment must not be negative")
    values = np.full(capex.shape, np.nan)
    defined = annual > 0
    values[defined] = capex[defined] / annual[defined]
    return values, np.where(defined, COMPLETE, NO_PAYBACK).astype(object)


def ambient_heat(generator_output, delivered) -> np.ndarray:
    """Ambient heat of heat-pump service rows: the positive part of output - delivered."""
    output, inputs = _array(generator_output, "generator output"), _array(delivered, "delivered")
    return np.maximum(output - inputs, 0.0)


def on_site_share(pv_self_consumed, solar_thermal_used, imported_carriers) -> tuple[np.ndarray, np.ndarray]:
    """E12 on-site share, %: (PV self-consumed + solar thermal used) / final energy.

    Final energy = imported carriers + PV self-consumed + solar thermal used.
    """
    pv, st, imported = (_array(v, n) for v, n in ((pv_self_consumed, "pv"), (solar_thermal_used, "solar thermal"),
                                                  (imported_carriers, "imported")))
    on_site = pv + st
    return quotient(on_site, imported + on_site, 100.0)


def iso52000_rer(import_renewable_primary, import_nonrenewable_primary, pv_self_consumed, solar_thermal_used,
                 ambient) -> tuple[np.ndarray, np.ndarray]:
    """E12 renewable energy ratio after EN ISO 52000-1, %, exports not credited (k_exp = 0).

    E_P,ren = imported renewable primary energy + PV self-consumed + solar thermal
    used + ambient heat (on-site terms with primary factor 1);
    E_P,nren = imported non-renewable primary energy; RER = E_P,ren / (E_P,ren + E_P,nren).
    """
    ren = sum(_array(v, n) for v, n in ((import_renewable_primary, "renewable primary"), (pv_self_consumed, "pv"),
                                        (solar_thermal_used, "solar thermal"), (ambient, "ambient")))
    nren = _array(import_nonrenewable_primary, "non-renewable primary")
    return quotient(ren, ren + nren, 100.0)


def target_met(value: float, comparator: str, low: float, high: float | None = None) -> bool | None:
    """Whether a value meets a target; None when the value is undefined."""
    if comparator not in COMPARATORS:
        raise ValueError(f"comparator must be one of {COMPARATORS}")
    if value is None or not np.isfinite(value):
        return None
    if comparator == "<":
        return bool(value < low)
    if comparator == "<=":
        return bool(value <= low)
    if comparator == ">":
        return bool(value > low)
    if comparator == ">=":
        return bool(value >= low)
    if high is None or not low <= high:
        raise ValueError("between needs value <= value_high")
    return bool(low <= value <= high)


def compliance(results: list) -> tuple[float, str]:
    """A compliance level from its conditions: 1.0 when all are met, else 0.0.

    Each result is True, False, ``"missing"`` (no KPI value) or
    ``"no_threshold"`` (no target). Any condition that cannot be evaluated
    makes the level 0.0 (not demonstrated) with a status naming why.
    """
    issues = []
    if any(result == "missing" for result in results):
        issues.append("condition_missing")
    if any(result == "no_threshold" for result in results):
        issues.append("condition_threshold_missing")
    if issues:
        return 0.0, ";".join(issues)
    return (1.0 if all(result is True for result in results) else 0.0), COMPLETE
