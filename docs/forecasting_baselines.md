# Forecasting Baselines

`supply_chain.forecasting` defines a typed forecaster interface and three transparent
baselines. Accuracy is **not** reported here: forecasts are evaluated only with temporal
backtests in Phase 07, so no score in this document or the code is claimed.

## Interface

```python
from supply_chain.forecasting import MovingAverage, run_forecast

result = run_forecast(demand, MovingAverage(window=28), cutoff="2011-09-30", horizon=28)
result.forecasts   # stock_code, cutoff, date, step, model, forecast
result.metadata    # model, params (+hash), cutoff, horizon, training window, series, ...
```

| Piece | Contract |
|---|---|
| `build_history(demand, cutoff)` | The **only** reader of the demand panel. Keeps rows dated ≤ cutoff, returns a dense date × series `HistoryMatrix` (`values` with NaN before a series starts or when missing, `trading` mask per date). Series with no row ≤ cutoff are omitted. |
| `Forecaster` | ABC with `name`, `params()` (JSON-serialisable) and `predict(history, future_dates) → (horizon × series)` array. |
| `run_forecast(demand, model, cutoff, horizon, zero_closed_weekdays=True)` | Validates horizon (integer 1–366) and cutoff (must have history), checks model output shape and finiteness, clips to ≥ 0, optionally zeroes closed weekdays, returns long-format `ForecastResult`. |

Forecasts are **daily point forecasts in units** for calendar days `cutoff+1 …
cutoff+horizon`; `step` is the 1-based horizon index.

## Baselines

All look back over **trading days only**, so shop closures are not treated as zero demand.
A series with no observed trading day yet forecasts 0.

| Model | Forecast | Params |
|---|---|---|
| `Naive` | last observed trading-day value, repeated | — |
| `SeasonalNaive` | value on the same weekday `season` days before, repeating the last observed season; 0 if that day was a closed day; falls back to `Naive` if unavailable | `season=7` (justified by the weekday profile in `exploratory_analysis.md`) |
| `MovingAverage` | mean of the last `window` observed trading days (fewer if the series is shorter) | `window=28` |

### Closed weekdays

With `zero_closed_weekdays=True` (default), weekdays on which the shop traded on fewer
than 10 % of their dates in the 364 days up to the cutoff are forecast as 0. On the real
data this identifies **Saturday**. This uses only information available at the cutoff.
Holiday closures (e.g. Christmas) are *not* known in advance and are not zeroed — an
explicit, documented source of error around year end.

## Edge cases (tested)

| Case | Behaviour |
|---|---|
| History shorter than `window` / `season` | uses available points / falls back to naive |
| All-zero history | forecasts 0 |
| Missing observations (NaN) | ignored when looking back |
| Series that starts after the cutoff | omitted (counted out of `metadata.series`) |
| Series with no trading-day observation | forecasts 0, counted in `series_without_trading_history` |
| Cutoff before any history | `DataContractError` |
| Horizon not an int in 1–366 | `ConfigurationError` |
| Model output wrong shape / non-finite | `DataContractError`; negative values clipped to 0 |

**Leakage test:** forecasts are identical when every value after the cutoff is replaced
(units and trading flags), for all three models.

## Performance (measured, informational)

On the full real panel (4,706 series), each baseline forecasts 28 days in < 1 s on the
reference machine (Windows 11, Python 3.13).

## Limitations

- Point forecasts only; uncertainty is estimated from backtest errors in later phases.
- Daily product-level demand is mostly lumpy (Phase 04), so large relative errors are
  expected for all baselines.
