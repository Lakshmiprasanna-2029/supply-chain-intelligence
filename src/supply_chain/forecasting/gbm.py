"""Global gradient-boosted tree forecaster with leakage-safe origin features.

One scikit-learn ``HistGradientBoostingRegressor`` (Poisson loss, suited to non-negative
counts) is trained across all series on historical origins (see
:mod:`supply_chain.features.origin`) and predicts every step of the horizon directly from
the cutoff. Everything happens inside :meth:`predict`, which only receives history up to
the cutoff, so training cannot see the future.

* **Train-only tuning** (``tune=True``): candidate settings are compared on the newest
  ``validation_fraction`` of *training* origins (a temporal hold-out), then the best is
  refit on all training origins.
* **Sparse-series fallback**: series with fewer than ``min_series_history`` observed
  trading days at the cutoff are forecast by a :class:`MovingAverage` instead.
* **Determinism**: fixed ``random_state``; training-row subsampling uses a seeded RNG.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from supply_chain.core.exceptions import ConfigurationError
from supply_chain.features.origin import (
    CATEGORICAL_FEATURES,
    FEATURE_NAMES,
    FeatureConfig,
    HistoryStats,
    origin_features,
    training_examples,
)
from supply_chain.forecasting.base import FloatMatrix, Forecaster, HistoryMatrix
from supply_chain.forecasting.baselines import MovingAverage


@dataclass(frozen=True, slots=True)
class TreeParams:
    learning_rate: float = 0.05
    max_iter: int = 200
    max_leaf_nodes: int = 31
    min_samples_leaf: int = 50
    l2_regularization: float = 1.0

    def __post_init__(self) -> None:
        if not 0 < self.learning_rate <= 1:
            raise ConfigurationError("learning_rate must be within (0, 1]")
        if self.max_iter < 1 or self.max_leaf_nodes < 2 or self.min_samples_leaf < 1:
            raise ConfigurationError("max_iter >= 1, max_leaf_nodes >= 2, min_samples_leaf >= 1")
        if self.l2_regularization < 0:
            raise ConfigurationError("l2_regularization must be >= 0")


DEFAULT_TUNING_GRID: tuple[TreeParams, ...] = (
    TreeParams(learning_rate=0.05, max_iter=200, max_leaf_nodes=31),
    TreeParams(learning_rate=0.1, max_iter=100, max_leaf_nodes=15),
    TreeParams(learning_rate=0.05, max_iter=300, max_leaf_nodes=63, min_samples_leaf=100),
)


@dataclass(slots=True)
class GradientBoostingForecaster(Forecaster):
    """Global Poisson gradient boosting over origin features (see module docstring)."""

    tree: TreeParams = field(default_factory=TreeParams)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    min_series_history: int = 28
    fallback_window: int = 28
    max_train_rows: int = 400_000
    tune: bool = False
    tuning_grid: tuple[TreeParams, ...] = DEFAULT_TUNING_GRID
    validation_fraction: float = 0.25
    random_state: int = 0
    _info: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    name: ClassVar[str] = "gradient_boosting"

    def __post_init__(self) -> None:
        if self.min_series_history < 1 or self.fallback_window < 1:
            raise ConfigurationError("min_series_history and fallback_window must be >= 1")
        if self.max_train_rows < 100:
            raise ConfigurationError("max_train_rows must be >= 100")
        if not 0 < self.validation_fraction < 1:
            raise ConfigurationError("validation_fraction must be within (0, 1)")
        if self.tune and not self.tuning_grid:
            raise ConfigurationError("tuning_grid must not be empty when tune=True")

    def params(self) -> dict[str, Any]:
        return {
            "tree": _tree_dict(self.tree),
            "features": {
                "origin_step_days": self.features.origin_step_days,
                "lookback_days": self.features.lookback_days,
                "min_origin_history_days": self.features.min_origin_history_days,
                "names": list(FEATURE_NAMES),
            },
            "min_series_history": self.min_series_history,
            "fallback_window": self.fallback_window,
            "max_train_rows": self.max_train_rows,
            "tune": self.tune,
            "tuning_grid": [_tree_dict(t) for t in self.tuning_grid] if self.tune else [],
            "validation_fraction": self.validation_fraction,
            "random_state": self.random_state,
            "loss": "poisson",
        }

    def run_info(self) -> dict[str, Any]:
        return dict(self._info)

    # ------------------------------------------------------------------ internals

    def _model(self, tree: TreeParams) -> HistGradientBoostingRegressor:
        categorical = [name in CATEGORICAL_FEATURES for name in FEATURE_NAMES]
        return HistGradientBoostingRegressor(
            loss="poisson",
            learning_rate=tree.learning_rate,
            max_iter=tree.max_iter,
            max_leaf_nodes=tree.max_leaf_nodes,
            min_samples_leaf=tree.min_samples_leaf,
            l2_regularization=tree.l2_regularization,
            categorical_features=categorical,
            early_stopping=False,
            random_state=self.random_state,
        )

    def _subsample(self, n_rows: int) -> npt.NDArray[np.int64]:
        if n_rows <= self.max_train_rows:
            return np.arange(n_rows, dtype=np.int64)
        rng = np.random.default_rng(self.random_state)
        return np.sort(rng.choice(n_rows, size=self.max_train_rows, replace=False))

    def _select_tree(
        self, x: pd.DataFrame, y: npt.NDArray[np.float64], origins: npt.NDArray[np.int64]
    ) -> tuple[TreeParams, list[dict[str, Any]]]:
        unique = np.unique(origins)
        n_val = max(1, round(len(unique) * self.validation_fraction))
        if len(unique) - n_val < 1:
            return self.tree, []
        val_origins = unique[-n_val:]
        val = np.isin(origins, val_origins)
        scores: list[dict[str, Any]] = []
        for tree in self.tuning_grid:
            model = self._model(tree).fit(x[~val], y[~val])
            mae = float(np.mean(np.abs(model.predict(x[val]) - y[val])))
            scores.append({"tree": _tree_dict(tree), "validation_mae": round(mae, 6)})
        best = int(np.argmin([float(s["validation_mae"]) for s in scores]))
        return self.tuning_grid[best], scores

    # ------------------------------------------------------------------ API

    def predict(self, history: HistoryMatrix, future_dates: pd.DatetimeIndex) -> FloatMatrix:
        horizon, n_series = len(future_dates), len(history.codes)
        fallback = MovingAverage(self.fallback_window).predict(history, future_dates)
        sparse = history.n_obs < self.min_series_history
        stats = HistoryStats.from_history(history)
        x_all, y_all, origins_all = training_examples(stats, horizon, self.features)
        info: dict[str, Any] = {
            "training_rows_available": len(y_all),
            "training_origins": len(np.unique(origins_all)),
            "sparse_fallback_series": int(sparse.sum()),
        }
        if len(y_all) < 100 or sparse.all():
            info["status"] = "fallback_only"
            info["reason"] = "too few training rows" if len(y_all) < 100 else "all series sparse"
            self._info = info
            return fallback

        keep = self._subsample(len(y_all))
        x = x_all.iloc[keep][list(FEATURE_NAMES)].reset_index(drop=True)
        y, origins = y_all[keep], origins_all[keep]
        tree, scores = self._select_tree(x, y, origins) if self.tune else (self.tree, [])
        model = self._model(tree).fit(x, y)

        steps = np.arange(1, horizon + 1, dtype=np.int64)
        x_pred = origin_features(stats, len(history.dates) - 1, steps)
        pred = model.predict(x_pred[list(FEATURE_NAMES)]).reshape(horizon, n_series)
        out = np.where(sparse[None, :], fallback, pred)
        info.update(
            {
                "status": "trained",
                "training_rows_used": len(y),
                "selected_tree": _tree_dict(tree),
                "tuning_scores": scores,
            }
        )
        self._info = info
        return np.asarray(out, dtype=np.float64)


def _tree_dict(tree: TreeParams) -> dict[str, Any]:
    return {
        "learning_rate": tree.learning_rate,
        "max_iter": tree.max_iter,
        "max_leaf_nodes": tree.max_leaf_nodes,
        "min_samples_leaf": tree.min_samples_leaf,
        "l2_regularization": tree.l2_regularization,
    }
