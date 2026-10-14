# Advanced Forecasting

Phase 06 adds leakage-aware features (`supply_chain.features`) and one tabular model,
`GradientBoostingForecaster` (`supply_chain.forecasting.gbm`). **No claim of superiority
over the baselines is made here.** Comparisons are produced only by the temporal
backtests of Phase 07 (`docs/forecast_evaluation.md`).

## Why this model

- Demand is mostly lumpy/intermittent count data (Phase 04) → a tree model with
  **Poisson loss** (non-negative, count-appropriate) trained **globally** across series, so
  sparse series borrow strength from others.
- scikit-learn's `HistGradientBoostingRegressor` is already a dependency-light, deterministic
  choice. LightGBM was considered but is not installed and is not required; no deep learning
  is used (not justified by data size or evaluation).

## Features (direct multi-horizon)

For a forecast origin *o* and step *h* the target is units on day *o+h*. Every feature uses
rows dated ≤ *o* plus calendar attributes of the target date (known in advance).

| Feature | Definition (window stats over observed trading days only) |
|---|---|
| `step` | *h* |
| `target_day_of_week`, `target_month` (categorical), `target_day_of_month`, `target_week_of_year` | calendar of *o+h* |
| `target_weekday_trading_share` | share of that weekday's dates in the 364 days ≤ *o* on which the shop traded |
| `mean_7`, `mean_28`, `mean_91` | mean units per observed trading day in the last 7/28/91 calendar days |
| `std_28`, `nonzero_share_28` | population std and share of days with sales, last 28 days |
| `same_weekday_mean_4` | mean of the last 4 observed values on the target's weekday that are ≤ *o* |
| `last_value` | last observed trading-day value |
| `days_since_last_sale`, `age_days` | days since the last sale / since the series started (NaN if none) |
| `price_last`, `price_ratio_91` | last observed unit price at *o* and its ratio to the 91-day mean price (prices are realised averages, carried forward from the past only) |

Missing values stay NaN (handled natively by the model). Stock codes are not used as
features.

**Training examples.** Origins every `origin_step_days` (7) over the last `lookback_days`
(364) up to `cutoff − horizon`, requiring `min_origin_history_days` (28) of history; all
steps 1…horizon. An example is kept only if the series had started by the origin and the
target day is an observed trading day (holiday closures are unknowable in advance;
known-closed weekdays are zeroed by `run_forecast`). Hence **all targets are ≤ cutoff**.

## Model and configuration

| Setting | Default |
|---|---|
| Loss | Poisson |
| `TreeParams` | learning_rate 0.05, max_iter 200, max_leaf_nodes 31, min_samples_leaf 50, l2 1.0; no early stopping |
| `max_train_rows` | 400,000 (seeded subsample without replacement when exceeded) |
| `min_series_history` | 28 observed trading days — sparser series use `MovingAverage(28)` |
| `tune` | off; when on, each `TreeParams` in `tuning_grid` is trained on older training origins and scored by MAE on the newest 25 % (`validation_fraction`) — **training data only** — then the winner is refit on all training origins |
| `random_state` | 0 |

If fewer than 100 training rows exist (or every series is sparse) the model returns the
fallback forecasts and reports `status="fallback_only"`.

`run_forecast(...).metadata["run_info"]` records training rows available/used, number of
origins, sparse-fallback series, selected tree parameters and tuning scores. The full
configuration (including the feature list) is in `metadata["params"]`. Fitted models are
not serialised (they are retrained per cutoff).

```python
from supply_chain.forecasting import GradientBoostingForecaster, run_forecast

result = run_forecast(demand, GradientBoostingForecaster(), cutoff="2011-09-30", horizon=28)
```

## Tests

Hand-calculated window statistics, same-weekday means, recency/age, price features;
features unchanged when rows after the origin change; training targets never exceed the
cutoff; closed target days and not-yet-started series excluded; forecasts unchanged when
data after the cutoff is perturbed; deterministic training (including subsampling);
sparse fallback equals `MovingAverage`; tuning picks the lowest validation MAE.

## Measured runtime (informational)

300 high-volume real series, cutoff 2011-09-30, horizon 28: ~5 s, 320,891 training rows
from 49 origins (reference machine). Accuracy: see Phase 07.

## Limitations

- Point forecasts only. Demand censoring by stock-outs is not modelled.
- Year-end closures are not forecast (no advance holiday calendar).
- Global model may underfit idiosyncratic series; per-series models were not attempted.
