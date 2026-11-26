"""B3: Gaussian priors on bridge parameters, posterior report and the allocation within a group.

A prior is ``{"mean": m, "sd": s}`` on one parameter: Gaussian, truncated to the parameter's bounds,
s > 0 and m inside the bounds. The tool supplies no default prior: each one is stated in the
calibration configuration, ideally with its source in ``description``.

The estimate with priors is the MAP of the session 1 problem (``estimate.solve`` with prior
pseudo-observations); the posterior covariance is ``(J' W J + diag(1/sd^2))^-1``.

Allocation. When several parameters of one group (for example infiltration and the opaque U scale,
both in H) have priors, the data fix the group's lumped quantity lambda (H, the balance temperature,
the AHU energy) and the priors decide the split. For a linear lambda and Gaussian priors the change
of lambda carried by parameter i is

    share_i = sd_i^2 (d lambda / d p_i)^2 / sum_j sd_j^2 (d lambda / d p_j)^2

which is reported next to the MAP's own split as a check.
"""
from __future__ import annotations

import math

import numpy as np

PRIOR_KEYS = {"mean", "sd"}
# Lumped quantity of each group, from extract.lumped(): the allocation check differentiates it.
GROUP_QUANTITY = {"H": "H_heating_full_W_K", "balance": "balance_temperature_C",
                  "ventilation": "annual_ahu_heating_kWh", "base": None, "meter": None}
DATA_INFORMED_SHRINKAGE = 0.5


def validate_prior(item: dict, label: str) -> dict | None:
    prior = item.get("prior")
    if prior is None:
        return None
    if not isinstance(prior, dict) or set(prior) != PRIOR_KEYS:
        raise ValueError(f"{label}.prior needs exactly {sorted(PRIOR_KEYS)}")
    for key in PRIOR_KEYS:
        value = prior[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{label}.prior.{key} must be a finite number")
    if prior["sd"] <= 0:
        raise ValueError(f"{label}.prior.sd must be above 0")
    if not item["low"] <= prior["mean"] <= item["high"]:
        raise ValueError(f"{label}.prior.mean {prior['mean']} is outside the bounds [{item['low']}, {item['high']}]")
    return dict(mean=float(prior["mean"]), sd=float(prior["sd"]))


def arrays(parameters: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    mean = np.array([item["prior"]["mean"] if item.get("prior") else math.nan for item in parameters])
    sd = np.array([item["prior"]["sd"] if item.get("prior") else math.nan for item in parameters])
    return mean, sd


def posterior_report(parameters: list[dict], theta: np.ndarray, sd_post: np.ndarray) -> dict:
    """Per parameter: prior, posterior, shrinkage 1 - sd_post/sd_prior and whether the data informed it."""
    out = {}
    for i, item in enumerate(parameters):
        prior = item.get("prior")
        entry = dict(posterior_mean=float(theta[i]), posterior_sd=float(sd_post[i]))
        if prior:
            shrinkage = 1.0 - float(sd_post[i]) / prior["sd"]
            entry.update(prior_mean=prior["mean"], prior_sd=prior["sd"], shrinkage=shrinkage,
                         data_informed=bool(shrinkage >= DATA_INFORMED_SHRINKAGE),
                         moved_from_prior_in_prior_sd=float((theta[i] - prior["mean"]) / prior["sd"]))
        else:
            entry.update(prior_mean=None, prior_sd=None, shrinkage=None, data_informed=True)
        out[item["name"]] = entry
    return out


def allocation(parameters: list[dict], groups: dict, theta: np.ndarray, derivative) -> dict:
    """For every group with several parameters: the MAP split of the change of the group's quantity
    against the closed-form linear-Gaussian split.

    ``derivative(name, quantity)`` returns d quantity / d parameter at the estimate.
    """
    out = {}
    by_group: dict[str, list[int]] = {}
    for i, item in enumerate(parameters):
        by_group.setdefault(groups[item["name"]], []).append(i)
    for group, indices in by_group.items():
        if len(indices) < 2:
            continue
        quantity = GROUP_QUANTITY.get(group)
        if quantity is None:
            out[group] = dict(status="not_applicable", reason="no lumped quantity defined for this group")
            continue
        names = [parameters[i]["name"] for i in indices]
        slopes = np.array([derivative(parameters[i]["name"], quantity) for i in indices])
        prior_sd = np.array([parameters[i]["prior"]["sd"] for i in indices])
        prior_mean = np.array([parameters[i]["prior"]["mean"] for i in indices])
        change = slopes * (theta[indices] - prior_mean)
        total = float(change.sum())
        closed = prior_sd ** 2 * slopes ** 2 / float(np.sum(prior_sd ** 2 * slopes ** 2))
        prior_effect = float(np.sum(np.abs(slopes) * prior_sd))
        if abs(total) < 0.05 * prior_effect:
            out[group] = dict(status="no_change", quantity=quantity, parameters=names,
                              change_of_quantity_from_prior=total,
                              reason="the data leave the group's quantity within 5 % of its prior spread, so the "
                                     "split between the parameters is not defined")
            continue
        map_share = change / total
        out[group] = dict(quantity=quantity, parameters=names, derivative=dict(zip(names, slopes.tolist())),
                          change_of_quantity_from_prior=total,
                          map_share=dict(zip(names, map_share.tolist())),
                          closed_form_share=dict(zip(names, closed.tolist())),
                          note="share of the change of the group's quantity carried by each parameter; the "
                               "closed form is sd_i^2 (dq/dp_i)^2 / sum_j sd_j^2 (dq/dp_j)^2. It assumes the "
                               "data fix only the group's quantity: other free parameters correlated with one "
                               "of these, or a very precise meter, make the MAP split differ")
    return out
