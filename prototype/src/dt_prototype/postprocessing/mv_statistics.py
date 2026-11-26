"""Measurement-and-verification statistics, pure functions (numpy and math only).

Fractional savings uncertainty after ASHRAE Guideline 14-2023, Informative
Annex B (Equations B-28 and B-30 to B-33):

- Without autocorrelation (B-28):
  dE_save / E_save = 1.26 t [MSE (1 + 2/n) m]^0.5 / (m E_base,n F),
  MSE = sum((Y - Yhat)^2) / (n - p), t with n - p degrees of freedom.
- With lag-1 autocorrelation rho of the baseline residuals (B-30 to B-32):
  n' = n (1 - rho) / (1 + rho); n is replaced by n' and MSE by
  MSE' = sum((Y - Yhat)^2) / (n' - p); t has n' - p degrees of freedom.
- Absolute uncertainty (B-33): dE_save = 1.26 t (E_base,m / E_base,n) [MSE (1 + 2/n) m]^0.5.

n and m are the numbers of baseline and reporting periods, p the number of
model parameters (change points treated as known, as the annex states),
E_base,n the mean baseline energy per period, E_base,m the mean predicted
baseline energy per reporting period and F the savings fraction.

The t value is ``t_value(confidence, dof, convention)``:
``two_sided`` is the usual two-sided interval, t(1 - alpha/2); ``annex_b_example``
is t(1 - alpha/4), which is the value 2.634 used in the annex example for
"95 %" with 10 degrees of freedom (equal to Excel's TINV(alpha/2, dof)).

rho is the lag-1 Pearson correlation of the baseline residuals in time order.
A rho at or below zero gives no correction, so n' never exceeds n.
"""
from __future__ import annotations

import math

import numpy as np

T_CONVENTIONS = ("two_sided", "annex_b_example")
AUTOCORRELATION = ("sub_monthly", "sub_monthly_rho_0_5", "never")


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (modified Lentz)."""
    tiny, qab, qap, qam = 1e-300, a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            return h
    raise ArithmeticError("incomplete beta continued fraction did not converge")


def regularized_beta(a: float, b: float, x: float) -> float:
    if not 0.0 <= x <= 1.0:
        raise ValueError("x must lie in [0, 1]")
    if x in (0.0, 1.0):
        return x
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_cdf(t: float, dof: float) -> float:
    """Student-t cumulative distribution function."""
    if dof <= 0:
        raise ValueError("degrees of freedom must be positive")
    tail = 0.5 * regularized_beta(dof / 2.0, 0.5, dof / (dof + t * t))
    return 1.0 - tail if t > 0 else tail


def t_quantile(q: float, dof: float) -> float:
    """Student-t quantile by bisection on the CDF (absolute accuracy 1e-12)."""
    if not 0.0 < q < 1.0:
        raise ValueError("q must lie in (0, 1)")
    if q < 0.5:
        return -t_quantile(1.0 - q, dof)
    low, high = 0.0, 1.0
    while t_cdf(high, dof) < q:
        high *= 2.0
    for _ in range(200):
        middle = 0.5 * (low + high)
        if t_cdf(middle, dof) < q:
            low = middle
        else:
            high = middle
        if high - low < 1e-12:
            break
    return 0.5 * (low + high)


def f_cdf(x: float, d1: float, d2: float) -> float:
    """Fisher F cumulative distribution function."""
    if d1 <= 0 or d2 <= 0:
        raise ValueError("degrees of freedom must be positive")
    if x <= 0:
        return 0.0
    return regularized_beta(d1 / 2.0, d2 / 2.0, d1 * x / (d1 * x + d2))


def f_quantile(q: float, d1: float, d2: float) -> float:
    """Fisher F quantile by bisection on the CDF (relative accuracy 1e-12)."""
    if not 0.0 < q < 1.0:
        raise ValueError("q must lie in (0, 1)")
    low, high = 0.0, 1.0
    while f_cdf(high, d1, d2) < q:
        high *= 2.0
    for _ in range(400):
        middle = 0.5 * (low + high)
        if f_cdf(middle, d1, d2) < q:
            low = middle
        else:
            high = middle
        if high - low < 1e-12 * max(1.0, high):
            break
    return 0.5 * (low + high)


def t_value(confidence: float, dof: float, convention: str = "two_sided") -> float:
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must lie in (0, 1)")
    if convention not in T_CONVENTIONS:
        raise ValueError(f"t convention must be one of {T_CONVENTIONS}")
    alpha = 1.0 - confidence
    return t_quantile(1.0 - alpha / (2.0 if convention == "two_sided" else 4.0), dof)


def lag1_autocorrelation(residuals) -> float:
    """Lag-1 Pearson correlation of a residual series in time order."""
    r = np.asarray(residuals, dtype=float)
    if r.size < 3 or not np.isfinite(r).all():
        raise ValueError("need at least three finite residuals")
    a, b = r[:-1], r[1:]
    if a.std() == 0 or b.std() == 0:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def savings_uncertainty(*, residuals, observed_baseline, n_parameters: int, reporting_predicted, reporting_observed,
                        confidence: float = 0.95, t_convention: str = "two_sided",
                        correct_autocorrelation: bool = False) -> dict:
    """Annex B savings and their uncertainty from baseline residuals and a reporting period."""
    residuals = np.asarray(residuals, dtype=float)
    baseline = np.asarray(observed_baseline, dtype=float)
    predicted, observed = np.asarray(reporting_predicted, float), np.asarray(reporting_observed, float)
    n, m, p = residuals.size, predicted.size, int(n_parameters)
    if baseline.size != n or observed.size != m or m == 0 or p < 1:
        raise ValueError("inconsistent baseline or reporting arrays, or no parameters")
    if not (np.isfinite(residuals).all() and np.isfinite(baseline).all() and np.isfinite(predicted).all()
            and np.isfinite(observed).all()):
        raise ValueError("savings uncertainty needs finite values")
    rho = lag1_autocorrelation(residuals) if correct_autocorrelation else 0.0
    rho_used = max(rho, 0.0)
    n_eff = n * (1.0 - rho_used) / (1.0 + rho_used)
    if n_eff - p <= 0:
        raise ValueError("too few independent baseline periods for the number of parameters")
    sse = float(np.sum(residuals ** 2))
    mse = sse / (n_eff - p)
    t = t_value(confidence, n_eff - p, t_convention)
    mean_base_n = float(baseline.mean())
    savings = float(predicted.sum() - observed.sum())
    base_m = float(predicted.sum())
    fraction = savings / base_m if base_m > 0 else math.nan
    spread = math.sqrt(mse * (1.0 + 2.0 / n_eff) * m)
    absolute = 1.26 * t * (base_m / m) / mean_base_n * spread
    fractional = 1.26 * t * spread / (m * mean_base_n * fraction) if fraction > 0 else math.nan
    return dict(n=n, m=m, p=p, rho=rho, n_effective=n_eff, mse=mse, t=t, mean_baseline_per_period=mean_base_n,
                mean_predicted_per_reporting_period=base_m / m, savings=savings, savings_fraction=fraction,
                absolute_uncertainty=absolute, fractional_uncertainty=fractional)
