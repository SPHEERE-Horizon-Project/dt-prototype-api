"""B4: indirect inference for engines that differ from the bridge algebra (Dynamic_RC, Monthly_SS_simplified).

The bridge estimator g (the session 1-3 least squares on the VBDD balance) is the auxiliary model.
It is applied to the measured meters, giving theta0 = g(E_measured), and to the engine's own meters at a
trial theta, giving theta~(theta) = g(E_engine(theta)), with the same rows, the same weights (those of the
measured fit, held fixed), the same priors and the known terms evaluated where the estimator evaluates
them. The structural estimate solves theta~(theta) = theta0 by the fixed-point update

    theta_{k+1} = theta_k + (theta0 - theta~(theta_k))         (projected to the bounds)

(Gourieroux, Monfort and Renault 1993; Smith 1993). Its covariance follows from the binding matrix
B = d theta~ / d theta (finite differences, one engine run per parameter and period):

    Cov(theta^) = B^-1 Cov(theta0) B^-T.

With an engine that equals the bridge algebra (Monthly_SS, Monthly_SS_VBDD) the binding is the
identity and one iteration leaves theta unchanged.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

import numpy as np

from . import estimate as est


def auxiliary_estimate(problem: est.Problem, observed: np.ndarray, weights: np.ndarray, start: np.ndarray,
                       max_iterations: int) -> np.ndarray:
    """The bridge estimator applied to another observation vector (weights fixed, same priors and model)."""
    auxiliary = replace(problem, observed=np.asarray(observed, float), weighting="fixed",
                        fixed_weights=np.asarray(weights, float), history=[])
    return est.solve(auxiliary, start, max_iterations, tolerance=1e-9)["theta"]


def run(problem: est.Problem, theta0: np.ndarray, covariance0: np.ndarray, weights: np.ndarray,
        simulate: Callable[[np.ndarray, str], np.ndarray], runs_per_simulation: int, budget: int,
        iterations: int, max_aux_iterations: int, tolerance_sd: float = 0.05,
        absolute_fraction: float = 0.002) -> dict:
    """Fixed-point indirect inference and the binding-matrix covariance.

    ``simulate(theta, tag)`` runs the engine and returns its meter values on the used rows; it costs
    ``runs_per_simulation`` engine runs; ``budget`` is the number of engine runs still available.
    """
    sd0 = np.sqrt(np.maximum(np.diag(covariance0), 0.0))
    # 0.05 standard errors, but never coarser than 0.2 % of the bound range: against a model-form misfit the
    # auxiliary standard errors are inflated and would stop the iteration early
    threshold = np.minimum(tolerance_sd * np.where(sd0 > 0, sd0, np.inf), absolute_fraction * problem.span)
    theta = np.asarray(theta0, float).copy()
    history, runs, stop = [], 0, "iterations"
    engine, tilde = None, None
    for k in range(1, iterations + 1):
        if runs + runs_per_simulation > budget:
            stop = "budget"
            break
        engine = simulate(theta, f"it{k}")
        runs += runs_per_simulation
        tilde = auxiliary_estimate(problem, engine, weights, theta, max_aux_iterations)
        gap = theta0 - tilde
        history.append(dict(iteration=k, **{f"theta_{n}": float(v) for n, v in zip(problem.names, theta)},
                            **{f"auxiliary_{n}": float(v) for n, v in zip(problem.names, tilde)},
                            **{f"gap_{n}": float(v) for n, v in zip(problem.names, gap)},
                            max_gap_in_sd=float(np.max(np.abs(gap) / np.where(sd0 > 0, sd0, np.inf)))
                            if np.any(sd0 > 0) else None))
        if np.all(np.abs(gap) <= threshold):
            stop = "converged"
            break
        theta = np.clip(theta + gap, problem.low, problem.high)
        engine, tilde = None, None
    if engine is None:   # the loop ended after an update: evaluate the final theta once more if possible
        if runs + runs_per_simulation <= budget:
            engine = simulate(theta, "final")
            runs += runs_per_simulation
            tilde = auxiliary_estimate(problem, engine, weights, theta, max_aux_iterations)
    binding, covariance, binding_status = None, covariance0, "not_computed"
    p = len(theta)
    if tilde is not None and runs + p * runs_per_simulation <= budget:
        columns = []
        for i in range(p):
            step = problem.jacobian_step * problem.span[i]
            moved = theta.copy()
            moved[i] = moved[i] + step if moved[i] + step <= problem.high[i] else moved[i] - step
            moved_tilde = auxiliary_estimate(problem, simulate(moved, f"binding_{problem.names[i]}"), weights,
                                             moved, max_aux_iterations)
            runs += runs_per_simulation
            columns.append((moved_tilde - tilde) / (moved[i] - theta[i]))
        binding = np.column_stack(columns)
        try:
            inverse = np.linalg.inv(binding)
            covariance = inverse @ covariance0 @ inverse.T
            binding_status = "computed"
        except np.linalg.LinAlgError:
            binding_status = "singular"
    elif tilde is None:
        binding_status = "no_final_evaluation"
    else:
        binding_status = "budget"
    # D4: at a bound the auxiliary estimate is clipped, so a zero gap there carries no information: the fixed
    # point is not identified even if the iteration "converged"
    at_bound = sorted({problem.names[i] for t_ in (np.asarray(theta0, float), tilde) if t_ is not None
                       for i in range(p) if min(t_[i] - problem.low[i], problem.high[i] - t_[i])
                       <= 1e-6 * problem.span[i]})
    if stop == "converged" and at_bound:
        stop = "at_bound"
    return dict(theta=theta, theta0=np.asarray(theta0, float), stop_reason=stop, history=history, runs=runs,
                engine=engine, auxiliary_at_theta=tilde, binding=binding, binding_status=binding_status,
                covariance=covariance, covariance_auxiliary=covariance0, at_bound=at_bound)
