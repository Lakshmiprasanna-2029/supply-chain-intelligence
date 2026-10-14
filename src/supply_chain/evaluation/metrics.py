"""Point-forecast error metrics with explicit undefined cases.

All metrics take equal-length arrays of actuals and forecasts (finite, actuals >= 0) and
return ``float`` or ``None`` when the metric is mathematically undefined:

* ``mae``  = mean |y - f| (units).
* ``rmse`` = sqrt(mean (y - f)^2) (units).
* ``bias`` = mean (f - y) (units; positive = over-forecast).
* ``wape`` = sum |y - f| / sum y. If sum y == 0: 0.0 when every error is 0, else ``None``
  (no demand to normalise by).
* ``mase`` = MAE / scale, where ``scale`` is the in-sample MAE of a seasonal-naive
  forecast on the training history (:func:`mase_scale`). ``None`` when scale is 0, NaN or
  missing (e.g. an all-zero or too-short history).

Empty inputs give ``None`` for every metric.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from supply_chain.core.exceptions import DataContractError

FloatArray = npt.NDArray[np.float64]


def _arrays(actual: npt.ArrayLike, forecast: npt.ArrayLike) -> tuple[FloatArray, FloatArray]:
    y = np.asarray(actual, dtype=np.float64)
    f = np.asarray(forecast, dtype=np.float64)
    if y.ndim != 1 or f.ndim != 1:
        raise DataContractError("actual and forecast must be one-dimensional")
    if y.shape != f.shape:
        raise DataContractError(f"shape mismatch: actual {y.shape} vs forecast {f.shape}")
    if not (np.isfinite(y).all() and np.isfinite(f).all()):
        raise DataContractError("actual and forecast must be finite (no NaN/inf)")
    if (y < 0).any():
        raise DataContractError("actual demand must be non-negative")
    return y, f


def mae(actual: npt.ArrayLike, forecast: npt.ArrayLike) -> float | None:
    y, f = _arrays(actual, forecast)
    return None if y.size == 0 else float(np.mean(np.abs(y - f)))


def rmse(actual: npt.ArrayLike, forecast: npt.ArrayLike) -> float | None:
    y, f = _arrays(actual, forecast)
    return None if y.size == 0 else float(np.sqrt(np.mean((y - f) ** 2)))


def bias(actual: npt.ArrayLike, forecast: npt.ArrayLike) -> float | None:
    y, f = _arrays(actual, forecast)
    return None if y.size == 0 else float(np.mean(f - y))


def wape(actual: npt.ArrayLike, forecast: npt.ArrayLike) -> float | None:
    y, f = _arrays(actual, forecast)
    if y.size == 0:
        return None
    abs_err = float(np.sum(np.abs(y - f)))
    total = float(np.sum(y))
    if total == 0.0:
        return 0.0 if abs_err == 0.0 else None
    return abs_err / total


def mase(actual: npt.ArrayLike, forecast: npt.ArrayLike, scale: float | None) -> float | None:
    error = mae(actual, forecast)
    if error is None or scale is None or not np.isfinite(scale) or scale <= 0:
        return None
    return error / scale


def mase_scale(history: npt.ArrayLike, season: int = 7) -> float | None:
    """In-sample MAE of the seasonal-naive forecast ``y[t] ≈ y[t - season]``.

    NaN entries (not yet started / missing) are skipped pairwise. ``None`` when fewer than
    one valid pair exists or the scale is zero.
    """
    if season < 1:
        raise DataContractError("season must be >= 1")
    h = np.asarray(history, dtype=np.float64)
    if h.ndim != 1:
        raise DataContractError("history must be one-dimensional")
    if h.size <= season:
        return None
    diff = np.abs(h[season:] - h[:-season])
    diff = diff[np.isfinite(diff)]
    if diff.size == 0:
        return None
    value = float(diff.mean())
    return value if value > 0 else None
