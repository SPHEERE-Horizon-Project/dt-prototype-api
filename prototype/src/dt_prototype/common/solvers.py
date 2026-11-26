"""Static forward-solver capabilities, ordered comparison selections and the method registry.

This catalogue owns names/options, not physics or dynamic plugin loading.
Adapters remain in their components. Keep selection order stable because it
also determines exported comparison order and run provenance. The method
registry at the end declares every method with its role (see
docs/method_registry.md).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Solver:
    name: str
    resolution: str
    models: tuple[str, ...] = ()
    supports_collapse: bool = False
    common_cli: bool = True


SOLVERS = (
    Solver("Dynamic_RC", "dynamic", ("5R1C", "7R2C")),
    Solver("Monthly_SS", "monthly"),
    Solver("Monthly_SS_simplified", "monthly", supports_collapse=True),
    Solver("Monthly_SS_VBDD", "monthly", supports_collapse=True, common_cli=False),
)
FORWARD_ENGINES = tuple(solver.name for solver in SOLVERS)
ENGINE_CHOICES = ("all", *FORWARD_ENGINES)
COMMON_CLI_ENGINES = tuple(solver.name for solver in SOLVERS if solver.common_cli)
RC_MODELS = next(solver.models for solver in SOLVERS if solver.name == "Dynamic_RC")
DIAGNOSTICS = ("full", "core")


def get_solver(name):
    for solver in SOLVERS:
        if solver.name == name:
            return solver
    raise ValueError(f"Unknown thermal engine {name}")


@dataclass(frozen=True)
class Selection:
    engine: str
    model: str | None = None
    solar: str = "direct"
    utilisation: str = "monthly_balance"


def comparison_selections(*, energy):
    """Native family/network cases, plus historical energy-only VBDD variants."""
    selections = tuple(
        Selection(solver.name, model)
        for solver in SOLVERS for model in (solver.models or (None,))
    )
    if energy:
        selections += (Selection("Monthly_SS_VBDD", solar="temperature_linear"),
                       Selection("Monthly_SS_VBDD", utilisation="fixed"))
    return selections


# --- Method registry ----------------------------------------------------------------
# One declaration of every calculation method with its role. The forward
# catalogue above stays the source of the forward names and their order;
# the registry adds roles, inputs, products and status, and lists the
# inverse backends, planned methods and superseded ones (with the methods that
# replace them). ``dt-methods`` prints it and writes
# docs/method_registry.md.

ROLES = ("forward", "conversion", "inverse", "hybrid")
RUNTIMES = ("main", "worker")
METHOD_STATUSES = ("implemented", "planned", "superseded")
METHOD_RESOLUTIONS = ("dynamic", "hourly", "daily", "monthly", "inherited")
# Products a method makes available: the KPI-layer stream names, plus the
# thermal results that Energy_carriers consumes.
PRODUCTS = ("thermal.dynamic", "thermal.monthly", "energy.annual", "energy.monthly", "energy.interval",
            "service.annual", "energy.manifest", "inverse.predictions", "inverse.metrics", "inverse.parameters")
# Inputs a method needs besides the products of other methods.
INPUTS = ("project_inputs", "weather", "energy_config", "interval_observations", "monthly_observations",
          "daily_observations", "parameter_table")


@dataclass(frozen=True)
class Method:
    id: str
    role: str
    resolution: str
    requires: tuple[str, ...]
    provides: tuple[str, ...]
    runtime: str = "main"
    status: str = "implemented"
    description: str = ""
    replaced_by: tuple[str, ...] = ()


_INVERSE = ("inverse.predictions", "inverse.metrics", "inverse.parameters")
_ENERGY = ("energy.annual", "energy.monthly", "energy.interval", "service.annual", "energy.manifest")
METHODS = (
    Method("Dynamic_RC", "forward", "dynamic", ("project_inputs", "weather"), ("thermal.dynamic",),
           description="5R1C and 7R2C resistance-capacitance networks, hourly or sub-hourly time steps"),
    Method("Monthly_SS", "forward", "monthly", ("project_inputs", "weather"), ("thermal.monthly",),
           description="Monthly semi-stationary balance with utilisation factors"),
    Method("Monthly_SS_simplified", "forward", "monthly", ("project_inputs", "weather"), ("thermal.monthly",),
           description="Simplified monthly balance; independent-zone sum or collapsed building"),
    Method("Monthly_SS_VBDD", "forward", "monthly", ("project_inputs", "weather"), ("thermal.monthly",),
           description="Variable-base degree-day monthly balance with solar surrogates"),
    Method("Energy_carriers", "conversion", "inherited", ("energy_config",), _ENERGY,
           description="Systems, carriers, renewables, primary energy, carbon and cost after any forward method; "
                       "needs thermal.dynamic or thermal.monthly"),
    Method("5p_monthly", "inverse", "monthly", ("monthly_observations", "weather"), _INVERSE,
           description="Five-parameter change-point energy signature (main process)"),
    Method("opendsm_billing", "inverse", "monthly", ("monthly_observations", "weather"), _INVERSE, runtime="worker",
           description="OpenDSM billing model; hourly series are aggregated to months first"),
    Method("opendsm_hourly", "inverse", "hourly", ("interval_observations", "weather"), _INVERSE, runtime="worker",
           description="OpenDSM hourly model, solar or non-solar variant"),
    Method("opendsm_daily", "inverse", "daily", ("daily_observations", "weather"), _INVERSE, runtime="worker",
           description="OpenDSM daily model; hourly series are summed to complete local days first"),
    Method("towt", "inverse", "hourly", ("interval_observations", "weather"), _INVERSE, status="superseded",
           replaced_by=("opendsm_hourly", "opendsm_daily"),
           description="Time-of-week-and-temperature baseline; the OpenDSM hourly and daily baselines replace a "
                       "classical TOWT implementation, so no native TOWT is developed (decision of 20 November 2026)."),
    Method("cp_daily", "inverse", "daily", ("daily_observations", "weather"), _INVERSE, status="superseded",
           replaced_by=("opendsm_daily",),
           description="Daily change-point baseline; the OpenDSM daily baseline replaces a native daily change-point "
                       "model, so none is developed (decision of 20 November 2026)."),
    Method("signature_calibration", "hybrid", "monthly",
           ("project_inputs", "weather", "monthly_observations", "parameter_table"), ("energy.monthly",),
           description="Calibration from energy-signature slopes and base loads (dt-calibrate, method signature)"),
    Method("sampled_calibration", "hybrid", "monthly",
           ("project_inputs", "weather", "monthly_observations", "parameter_table"), ("energy.monthly",),
           description="Calibration by a seeded sampled design ranked on training months "
                       "(dt-calibrate, method sampled)"),
    Method("bridge_calibration", "hybrid", "monthly",
           ("project_inputs", "weather", "monthly_observations", "parameter_table"), ("energy.monthly",),
           description="Calibration through the monthly balance equations, with meter and sub-meter attribution, "
                       "covariance and joint region (dt-calibrate, method bridge)"),
)


def _check_registry() -> None:
    ids = [method.id for method in METHODS]
    if len(set(ids)) != len(ids):
        raise AssertionError("duplicate method id")
    for method in METHODS:
        if (method.role not in ROLES or method.runtime not in RUNTIMES or method.status not in METHOD_STATUSES
                or method.resolution not in METHOD_RESOLUTIONS):
            raise AssertionError(f"invalid declaration of method {method.id}")
        if set(method.provides) - set(PRODUCTS) or set(method.requires) - set(INPUTS) - set(PRODUCTS):
            raise AssertionError(f"unknown input or product of method {method.id}")
        if (method.status == "superseded") != bool(method.replaced_by):
            raise AssertionError(f"method {method.id}: replaced_by is required for, and only for, superseded methods")
        for other in method.replaced_by:
            target = next((m for m in METHODS if m.id == other), None)
            if target is None or target.status != "implemented" or target.role != method.role:
                raise AssertionError(f"method {method.id}: {other} must be an implemented {method.role} method")
    forward = tuple(m.id for m in METHODS if m.role == "forward" and m.status == "implemented")
    if forward != FORWARD_ENGINES:
        raise AssertionError("forward methods must match the forward catalogue and its order")


_check_registry()


def methods(role: str | None = None, status: str | None = None) -> tuple[Method, ...]:
    """Registry entries, optionally filtered by role and status, in declaration order."""
    return tuple(m for m in METHODS if (role is None or m.role == role) and (status is None or m.status == status))


def get_method(method_id: str) -> Method:
    for method in METHODS:
        if method.id == method_id:
            return method
    raise ValueError(f"Unknown method {method_id}")


def registry_markdown() -> str:
    """The registry as the Markdown page docs/method_registry.md."""
    lines = ["# Method registry", "",
             "Generated by `dt-methods --markdown` from `src/dt_prototype/common/solvers.py`; do not edit by hand.",
             "", "| Method | Role | Resolution | Requires | Provides | Runtime | Status | Description |",
             "|---|---|---|---|---|---|---|---|"]
    for m in METHODS:
        replaced = f" Replaced by {', '.join(f'`{r}`' for r in m.replaced_by)}." if m.replaced_by else ""
        lines.append(f"| `{m.id}` | {m.role} | {m.resolution} | {', '.join(m.requires)} | {', '.join(m.provides)} "
                     f"| {m.runtime} | {m.status} | {m.description}{replaced} |")
    lines += ["", "Roles: forward (physical model from building inputs), conversion (systems and carriers after a "
              "forward model), inverse (data-driven model fitted to observations), hybrid (forward and inverse "
              "together, such as calibration). Planned methods are declared so that settings and documentation can "
              "name them; they cannot be run. Superseded methods are not developed: the methods named in their row "
              "replace them.", ""]
    return "\n".join(lines)


def main(argv=None) -> None:
    """``dt-methods``: print the registry as a table, as JSON, or as the Markdown page."""
    import argparse
    import json
    from dataclasses import asdict

    parser = argparse.ArgumentParser(description="List the calculation methods and their roles")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--json", action="store_true", help="Print the registry as JSON")
    group.add_argument("--markdown", action="store_true", help="Print docs/method_registry.md")
    args = parser.parse_args(argv)
    if args.json:
        print(json.dumps([asdict(m) for m in METHODS], indent=2))
    elif args.markdown:
        print(registry_markdown(), end="")
    else:
        width = max(len(m.id) for m in METHODS)
        for m in METHODS:
            print(f"{m.id:<{width}}  {m.role:<10}  {m.resolution:<9}  {m.runtime:<6}  {m.status}")
