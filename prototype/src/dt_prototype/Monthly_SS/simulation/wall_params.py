"""ISO 13790 construction heat-capacity parameters for the monthly method.

Re-exports the shared ISO 13786 implementation so that Monthly_SS and the
dynamic 5R1C use one identical C_m calculation (see
:mod:`dt_prototype.common.wall_dynamics` and docs/wall_dynamic_parameters.md).
``iso13790_capacity_kappa`` is the room-face value without surface films used
for C_m (corrected 15 Nov 2026).
"""

from __future__ import annotations

from dt_prototype.common.wall_dynamics import iso13786_kappa as iso13790_kappa  # noqa: F401
from dt_prototype.common.wall_dynamics import iso13790_capacity_kappa  # noqa: F401

__all__ = ["iso13790_kappa", "iso13790_capacity_kappa"]
