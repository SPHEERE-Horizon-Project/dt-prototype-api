"""Independent forward-physics engine adapters."""

from dt_prototype.Monthly_SS_simplified.engines.base import ForwardPhysicsEngine
from dt_prototype.Monthly_SS_simplified.engines.model3 import (
    Model3Engine,
    Model3Request,
)
from dt_prototype.Monthly_SS_simplified.engines.semi_stationary import (
    SemiStationaryEngine,
    SemiStationaryRequest,
)

__all__ = [
    "ForwardPhysicsEngine",
    "Model3Engine",
    "Model3Request",
    "SemiStationaryEngine",
    "SemiStationaryRequest",
]

# Canonical public names; legacy names remain compatible imports.
SimplifiedMonthlyEngine = Model3Engine
SimplifiedMonthlyRequest = Model3Request
__all__ += ["SimplifiedMonthlyEngine", "SimplifiedMonthlyRequest"]
