# OpenDSM 1.2.7 hourly metrics compatibility

The native hourly fitter counts nonzero regression coefficients for the full
model and each hour. Some hours legitimately select zero coefficients. Version
1.2.7 then constructs `BaselineMetrics(num_model_params=0)`, whose Pydantic field
requires `ge=1`, and raises after fitting. This caused both hourly variants to
fail for buildings 1 and 18 in the supplied case studies.

[opendsm_compat.py](<../src/dt_prototype/Inverse_models/opendsm_compat.py>) provides
a narrow worker-only context manager. It subclasses the installed metric class
and permits the actual nonnegative count (`ge=0`); all metric computations remain
in the installed class. Thus degrees of freedom are computed using the native
`n-p` rule with `p=0`, without fabricating a coefficient or setting `p=1`.
This preserves the native coefficient-count convention; it does not introduce
a new effective-degrees-of-freedom method or re-estimate an intercept count.

The adapter changes only the hourly module's metric binding for the duration of
one fit and restores it even on failure. It rejects other OpenDSM versions or an
unexpected original field constraint. It does not modify `site-packages`, fitted
coefficients, training data, predictions, library-wide billing metrics, temporal
features or solver equations. Workers execute tasks sequentially, so this local
context does not race other fits. A future parallel worker must preserve that
isolation or replace the context design.

Artifacts and manifests record patch ID
`opendsm-1.2.7-hourly-zero-coefficients-v1` and the number of zero-count metric
constructions. Affected models expose
`HOURLY_ZERO_COEFFICIENT_METRICS_COMPATIBILITY` and remain marked for review.
Native warnings/disqualifications are retained; `allow_disqualified` keeps its
existing explicit semantics. Older saved models can still be loaded without
inventing compatibility metadata.

The five-building rerun completes all 20 requested models. Every one of the
52,680 previously available predictions is unchanged. The four additional
hourly fits now produce inspectable predictions and scores. All native
uncertainty entries in this supplied comparison remain missing, as before;
the fix does **not** establish uncertainty calibration or supply missing values.
Single-year simulation fitting does not establish observed-building accuracy.

Regression tests reproduce the original metric exception, verify true-zero
counts, compare all serialized metrics for a positive count, reject negative
counts, check restoration after exceptions, and fit/reload the former failure
fixture. Full five-building evidence and plots are linked from the
[implementation report — optional archive](validation_archive.md).

Upstream development includes broader hourly uncertainty/metric changes in the
[OpenDSM changelog](https://github.com/opendsm/opendsm/blob/master/CHANGELOG.md).
A wholesale upgrade would require separate validation of predictions and
uncertainty; this release retains the pinned dependency and the scoped fix.

## Daily model eigenvectors under numpy 2 (added 15 November 2026)

With the pinned worker set (OpenDSM 1.2.7, numpy 2.5.4) the OpenDSM daily model
cannot be fitted at all: its split test (`ellipsoid_test.confidence_ellipse`)
takes `np.arctan2` of the eigenvectors of a 2x2 covariance matrix, and numpy 2
returns `np.linalg.eig` results as complex arrays even when every imaginary part
is zero (numpy 1 returned real arrays), so `arctan2` raises a `TypeError`.

`opendsm_compat.daily_eig_compatibility` (patch id
`opendsm-1.2.7-daily-real-eigen-v1`) replaces, for one daily fit or prediction and
only inside that OpenDSM module, the result of `np.linalg.eig` by its real parts
when all imaginary parts are exactly zero, which is what numpy 1 returned. Any
other result passes through unchanged and would fail as before. Calls are counted
and saved in the model payload (`real_eigen_calls`, `complex_eigen_calls`); the
module binding is restored afterwards, and the step refuses to run with another
OpenDSM version or a changed module. No coefficient, training value or prediction
is altered by the step itself.

Observed on the synthetic example: every eigen call had zero imaginary parts; the
daily fit recovered the synthetic load (validation CV(RMSE) about 1.2 %), and a
saved model reloads to identical predictions. The daily model's own selection is
discontinuous: rewriting the input CSV with pandas, which moved 73 hourly values
by at most 9e-16 kWh, changed daily predictions by up to 0.6 kWh/day. Reproducing a
daily fit therefore needs byte-identical inputs. This step is a decision for the
owner to confirm, like the hourly fix above.
