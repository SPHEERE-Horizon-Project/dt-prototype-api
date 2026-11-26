"""Narrow, reversible OpenDSM 1.2.7 compatibility steps (hourly metrics, daily eigenvectors).

Native hourly fitting counts nonzero coefficients, which can legitimately be
zero. Its BaselineMetrics field rejects zero before it can calculate n - p.
Accept the actual count; do not invent a parameter or change fitted predictions.
Only the worker's hourly module binding is changed, for one fit, then restored.
"""
from contextlib import contextmanager
from importlib.metadata import version

PATCH_ID = "opendsm-1.2.7-hourly-zero-coefficients-v1"


@contextmanager
def hourly_metrics_compatibility():
    import opendsm.eemeter.models.hourly.model as hourly_module
    from pydantic import Field

    if version("opendsm") != "1.2.7":
        raise RuntimeError("hourly metrics compatibility is reviewed only for OpenDSM 1.2.7")
    original = hourly_module.BaselineMetrics
    if not any(getattr(item, "ge", None) == 1
               for item in original.model_fields["num_model_params"].metadata):
        raise RuntimeError("OpenDSM metric contract changed; review compatibility before use")
    evidence = {"patch_id": PATCH_ID, "zero_parameter_metric_calls": 0,
                "parameter_count_policy": "native nonzero coefficient count, including zero"}

    class ZeroCoefficientMetrics(original):
        num_model_params: int = Field(ge=0, validate_default=True)

        def model_post_init(self, context):
            super().model_post_init(context)
            if self.num_model_params == 0:
                evidence["zero_parameter_metric_calls"] += 1

    hourly_module.BaselineMetrics = ZeroCoefficientMetrics
    try:
        yield evidence
    finally:
        hourly_module.BaselineMetrics = original


DAILY_PATCH_ID = "opendsm-1.2.7-daily-real-eigen-v1"


@contextmanager
def daily_eig_compatibility():
    """Daily model split test with numpy 2 eigen results.

    OpenDSM 1.2.7 computes an ellipse angle with ``np.arctan2`` on the
    eigenvectors of a 2x2 covariance matrix. numpy 2 returns complex arrays from
    ``np.linalg.eig`` even when every imaginary part is zero, which numpy 1
    returned as real arrays, and the daily fit then fails. Inside the daily
    ellipse module only, return the real parts when all imaginary parts are
    exactly zero (the numpy 1 result); anything else passes through unchanged.
    Calls are counted in the evidence; the module binding is restored after use.
    """
    import numpy as np
    import opendsm.eemeter.models.daily.utilities.ellipsoid_test as ellipse

    if version("opendsm") != "1.2.7":
        raise RuntimeError("daily eigen compatibility is reviewed only for OpenDSM 1.2.7")
    original = ellipse.np
    if original is not np:
        raise RuntimeError("OpenDSM daily ellipse module changed; review compatibility before use")
    evidence = {"patch_id": DAILY_PATCH_ID, "real_eigen_calls": 0, "complex_eigen_calls": 0,
                "policy": "real parts only when every imaginary part is exactly zero (numpy 1 behaviour)"}

    class _Linalg:
        def __getattr__(self, name):
            return getattr(np.linalg, name)

        def eig(self, matrix):
            values, vectors = np.linalg.eig(matrix)
            if np.iscomplexobj(values) and not values.imag.any() and not vectors.imag.any():
                evidence["real_eigen_calls"] += 1
                return values.real, vectors.real
            evidence["complex_eigen_calls"] += 1
            return values, vectors

    class _Numpy:
        linalg = _Linalg()

        def __getattr__(self, name):
            return getattr(np, name)

    ellipse.np = _Numpy()
    try:
        yield evidence
    finally:
        ellipse.np = original
