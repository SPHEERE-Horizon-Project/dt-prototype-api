"""B2: bounded least squares on the bridge prediction, its covariance, joint region and checks.

The model is a callable ``predict(theta) -> vector`` over the used rows (months of
one or several metered series). The estimator is a projected Levenberg-Marquardt
with a forward-difference Jacobian. Weighting:

- ``ols``: each series has its own residual variance (estimated, feasible GLS);
  with a single series this is ordinary least squares;
- ``wls_relative``: a stated relative meter error, weight 1/(sigma * predicted)^2.

Covariance: OLS ``(J' W J)^-1`` with W = 1/s_j^2 per series (for one series
``s^2 (J'J)^-1``); WLS ``(J' W J)^-1``. Joint 95 % region:
``(t - t^)' C^-1 (t - t^) <= P F(0.95; P, dof)``; marginal intervals use t(0.975; dof).

Robust covariance (decision D1, 19 November 2026): with OLS the variance of a series is assumed
constant over its months. Meter errors are usually proportional to the consumption, and the months
of one meter differ by a factor 5-10, so the model covariance can be too small (five-building
verification: joint coverage 0.65 on one building). ``robust_covariance`` is the HC3 sandwich
``A^-1 (sum_i (w_i e_i / (1 - h_ii))^2 J_i' J_i) A^-1`` with ``A = J' W J`` and the leverages
``h_ii = w_i J_i A^-1 J_i'``; it needs no noise model.

Priors (B3): a Gaussian prior (mean, sd) on a parameter is a pseudo-observation of the
parameter itself with weight 1/sd^2, so the estimate is the MAP within the bounds
(truncated prior) and the posterior covariance is ``(J' W J + diag(1/sd^2))^-1``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable

import numpy as np

from dt_prototype.postprocessing.mv_statistics import f_quantile, lag1_autocorrelation, t_quantile

WEIGHTINGS = ("ols", "wls_relative")


@dataclass
class Problem:
    names: list[str]
    low: np.ndarray
    high: np.ndarray
    observed: np.ndarray
    series: np.ndarray                      # series label per row
    predict: Callable[[np.ndarray], np.ndarray]
    weighting: str = "ols"
    relative_sd: float | None = None
    jacobian_step: float = 0.01             # fraction of the bound range
    history: list = field(default_factory=list)
    prior_mean: np.ndarray | None = None    # NaN where a parameter has no prior
    prior_sd: np.ndarray | None = None
    fixed_weights: np.ndarray | None = None  # weighting "fixed" (internal: known variances)

    @property
    def span(self) -> np.ndarray:
        return self.high - self.low

    @property
    def has_priors(self) -> bool:
        return self.prior_sd is not None and bool(np.isfinite(self.prior_sd).any())


def _prior_terms(problem: Problem, theta: np.ndarray):
    """Prior pseudo-observations: residual (mean - theta)/sd^2 contribution, information diag(1/sd^2), SSE."""
    p = len(theta)
    if not problem.has_priors:
        return np.zeros(p), np.zeros((p, p)), 0.0
    active = np.isfinite(problem.prior_sd)
    precision = np.where(active, 1.0 / np.where(active, problem.prior_sd, 1.0) ** 2, 0.0)
    difference = np.where(active, problem.prior_mean - theta, 0.0)
    return precision * difference, np.diag(precision), float(difference @ (precision * difference))


def _weights(problem: Problem, predicted: np.ndarray, residual: np.ndarray, n_parameters: int) -> np.ndarray:
    if problem.weighting == "fixed":
        return np.asarray(problem.fixed_weights, float)
    if problem.weighting == "wls_relative":
        scale = np.maximum(np.abs(predicted), 1e-9 * max(1.0, float(np.abs(problem.observed).max())))
        return 1.0 / (problem.relative_sd * scale) ** 2
    weights = np.empty(len(residual))
    total = len(residual)
    for label in np.unique(problem.series):
        mask = problem.series == label
        n = int(mask.sum())
        dof = max(n - n_parameters * n / total, 1.0)
        variance = float(residual[mask] @ residual[mask]) / dof
        floor = (1e-9 * max(1.0, float(np.mean(np.abs(problem.observed[mask]))))) ** 2
        weights[mask] = 1.0 / max(variance, floor)
    return weights


def jacobian(problem: Problem, theta: np.ndarray, base: np.ndarray) -> np.ndarray:
    columns = []
    for i in range(len(theta)):
        step = problem.jacobian_step * problem.span[i]
        if theta[i] + step > problem.high[i]:
            step = -step
        moved = theta.copy()
        moved[i] += step
        columns.append((problem.predict(moved) - base) / step)
    return np.column_stack(columns)


def solve(problem: Problem, start: np.ndarray, max_iterations: int = 8, tolerance: float = 1e-4) -> dict:
    """Projected Levenberg-Marquardt; weights are refreshed at the start of every iteration."""
    theta = np.clip(np.asarray(start, float), problem.low, problem.high)
    predicted = problem.predict(theta)
    lam, stop = 1e-3, "max_iterations"
    for iteration in range(1, max_iterations + 1):
        residual = problem.observed - predicted
        weights = _weights(problem, predicted, residual, len(theta))
        prior_g, prior_A, prior_sse = _prior_terms(problem, theta)
        sse = float(residual @ (weights * residual)) + prior_sse
        J = jacobian(problem, theta, predicted)
        A = J.T @ (J * weights[:, None]) + prior_A
        g = J.T @ (weights * residual) + prior_g
        accepted = False
        for _ in range(12):
            damped = A + lam * np.diag(np.maximum(np.diag(A), 1e-12))
            try:
                step = np.linalg.solve(damped, g)
            except np.linalg.LinAlgError:
                step = np.linalg.lstsq(damped, g, rcond=None)[0]
            trial = np.clip(theta + step, problem.low, problem.high)
            trial_prediction = problem.predict(trial)
            trial_residual = problem.observed - trial_prediction
            trial_sse = float(trial_residual @ (weights * trial_residual)) + _prior_terms(problem, trial)[2]
            if trial_sse <= sse:
                accepted = True
                moved = trial - theta
                theta, predicted = trial, trial_prediction
                lam = max(lam / 10.0, 1e-9)
                break
            lam *= 10.0
        problem.history.append(dict(iteration=iteration, **{n: float(v) for n, v in zip(problem.names, theta)},
                                    weighted_sse=trial_sse if accepted else sse, damping=lam, accepted=accepted))
        if not accepted:
            stop = "no_descent"
            break
        if np.all(np.abs(moved) <= tolerance * problem.span):
            stop = "converged"
            break
    return dict(theta=theta, predicted=predicted, stop_reason=stop, iterations=len(problem.history))


def uncertainty(problem: Problem, theta: np.ndarray, predicted: np.ndarray, confidence: float = 0.95) -> dict:
    """Covariance, correlation, marginal and joint intervals at the estimate."""
    residual = problem.observed - predicted
    n, p = len(residual), len(theta)
    dof = n - p
    if dof < 1:
        raise ValueError(f"{n} used rows for {p} parameters: no degree of freedom left")
    J = jacobian(problem, theta, predicted)
    weights = _weights(problem, predicted, residual, p)
    information = J.T @ (J * weights[:, None])
    prior_information = _prior_terms(problem, theta)[1]
    if problem.weighting == "ols" and len(np.unique(problem.series)) == 1 and not problem.has_priors:
        s2 = float(residual @ residual) / dof
        covariance = s2 * np.linalg.inv(J.T @ J)
    else:
        s2 = float(residual @ residual) / dof if problem.weighting == "ols" and len(np.unique(problem.series)) == 1 \
            else None
        covariance = np.linalg.inv(information + prior_information)
    information = information + prior_information
    sd = np.sqrt(np.maximum(np.diag(covariance), 0.0))
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = covariance / np.outer(sd, sd)
    t = t_quantile(0.5 + confidence / 2.0, dof)
    f = f_quantile(confidence, p, dof)
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    chi2 = float(residual @ (weights * residual)) if problem.weighting == "wls_relative" else None
    scaled = J / np.maximum(np.linalg.norm(J, axis=0), 1e-300)
    return dict(dof=dof, rows=n, residual_variance=s2, covariance=covariance, sd=sd, correlation=correlation,
                t_quantile=t, f_quantile=f, marginal_half_width=t * sd,
                joint_half_axes=np.sqrt(np.maximum(eigenvalues, 0.0) * p * f), joint_directions=eigenvectors,
                jacobian=J, weights=weights, chi2=chi2, condition_number=float(np.linalg.cond(scaled)),
                information=information)


COVARIANCES = ("auto", "model", "robust")
LEVERAGE_FLOOR = 0.05      # 1 - h_ii is not taken below this (a row with leverage 1 has no residual)


def robust_covariance(result: dict, residual: np.ndarray) -> np.ndarray:
    """HC3 sandwich covariance from ``uncertainty``'s Jacobian and weights (no prior term)."""
    J, w = result["jacobian"], result["weights"]
    A = J.T @ (J * w[:, None])
    inverse = np.linalg.inv(A)
    leverage = w * np.einsum("ij,jk,ik->i", J, inverse, J)
    scaled = w * residual / np.maximum(1.0 - leverage, LEVERAGE_FLOOR)
    meat = (J * (scaled ** 2)[:, None]).T @ J
    return inverse @ meat @ inverse


def with_covariance(result: dict, covariance: np.ndarray) -> dict:
    """``uncertainty``'s result with another covariance (standard errors, correlation, intervals)."""
    p = len(covariance)
    sd = np.sqrt(np.maximum(np.diag(covariance), 0.0))
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = covariance / np.outer(sd, sd)
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    return dict(result, covariance=covariance, sd=sd, correlation=correlation,
                marginal_half_width=result["t_quantile"] * sd,
                joint_half_axes=np.sqrt(np.maximum(eigenvalues, 0.0) * p * result["f_quantile"]),
                joint_directions=eigenvectors)


def information_share(J: np.ndarray, weights: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Share of each parameter's *conditional* information that comes from the ``mask`` rows.

    share_i = 1 - C_all,ii / C_without,ii, with C = (J'WJ)^-1 over all rows and over the rows outside
    ``mask``: the fraction of the precision of parameter i (given the others) that would be lost without
    those rows. A parameter that the other rows cannot separate from the rest gets a share near 1, even
    when its raw sensitivity there is large (for example AHU flow against infiltration in winter).
    """
    weighted = J * weights[:, None]
    total = J.T @ weighted
    rest = J[~mask].T @ weighted[~mask]
    scale = max(float(np.trace(total)), 1e-300)
    ridge = 1e-12 * scale * np.eye(len(total))
    c_all = np.linalg.inv(total + ridge)
    c_rest = np.linalg.inv(rest + ridge)
    with np.errstate(invalid="ignore", divide="ignore"):
        share = 1.0 - np.diag(c_all) / np.diag(c_rest)
    return np.clip(share, 0.0, 1.0)


def chi2_sf(x: float, dof: int) -> float:
    """Upper tail of chi-square (regularised gamma, series or continued fraction)."""
    if x <= 0:
        return 1.0
    a, z = dof / 2.0, x / 2.0
    if z < a + 1.0:
        term = total = 1.0 / a
        k = a
        for _ in range(1000):
            k += 1.0
            term *= z / k
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        lower = total * math.exp(-z + a * math.log(z) - math.lgamma(a))
        return max(0.0, 1.0 - lower)
    b, c, d = z + 1.0 - a, 1e300, 1.0 / (z + 1.0 - a)
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = b + an / c
        c = c if abs(c) > 1e-300 else 1e-300
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return h * math.exp(-z + a * math.log(z) - math.lgamma(a))


def checks(problem: Problem, theta: np.ndarray, predicted: np.ndarray, result: dict, *, setpoint_index=None,
           gains_W_m2=None, no_zone_heating=None, excluded_residuals=None) -> list[dict]:
    """Warnings for the calibration card; none of them stops the run."""
    out = []
    span = problem.span
    for i, name in enumerate(problem.names):
        if min(theta[i] - problem.low[i], problem.high[i] - theta[i]) <= 1e-6 * span[i]:
            out.append(dict(code="bound_active", parameter=name,
                            message=f"{name} is at a bound; its interval is not valid"))
    corr = result["correlation"]
    for i in range(len(theta)):
        for j in range(i + 1, len(theta)):
            if abs(corr[i, j]) > 0.95:
                out.append(dict(code="high_correlation", parameters=[problem.names[i], problem.names[j]],
                                value=float(corr[i, j]),
                                message="report the joint region: the data fix a combination of these parameters"))
    if result["condition_number"] > 30:
        out.append(dict(code="ill_conditioned", value=result["condition_number"],
                        message="the scaled Jacobian is ill-conditioned (collinear parameters)"))
    if setpoint_index is not None and not 15.0 <= theta[setpoint_index] <= 26.0:
        out.append(dict(code="setpoint_implausible", value=float(theta[setpoint_index]),
                        message="heating set point outside 15-26 C"))
    if gains_W_m2 is not None and not 0.0 <= gains_W_m2 <= 25.0:
        out.append(dict(code="gains_implausible", value=float(gains_W_m2),
                        message="implied useful gains outside 0-25 W/m2"))
    residual = problem.observed - predicted
    scale = np.sqrt(1.0 / result["weights"])
    standardised = residual / scale
    for label in np.unique(problem.series):
        mask = problem.series == label
        if mask.sum() >= 3:
            rho = lag1_autocorrelation(residual[mask])
            if math.isfinite(rho) and rho > 0.5:
                out.append(dict(code="residual_autocorrelation", series=str(label), value=float(rho),
                                message="lag-1 autocorrelation of the residuals above 0.5 (structure left)"))
    if np.any(np.abs(standardised) > 3.0):
        out.append(dict(code="large_residual", count=int(np.sum(np.abs(standardised) > 3.0)),
                        message="standardised residuals above 3 (model form or data problem)"))
    if result["chi2"] is not None:
        p_value = chi2_sf(result["chi2"], result["dof"])
        if p_value < 0.05:
            out.append(dict(code="chi2_misfit", value=p_value,
                            message="the residuals are larger than the stated meter error (chi-square p < 0.05)"))
    if no_zone_heating is not None:
        share = information_share(result["jacobian"], result["weights"], no_zone_heating)
        for name, value in zip(problem.names, share):
            if math.isfinite(value) and value > 0.5:
                out.append(dict(code="information_outside_heating", parameter=name, value=float(value),
                                message="the estimate rests on months without zone heating (for example AHU "
                                        "reheat outside the heating season)"))
    for item in excluded_residuals or []:
        out.append(item)
    return out
