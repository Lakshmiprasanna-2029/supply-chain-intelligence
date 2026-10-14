# Forecast Backtesting & Evaluation

`supply_chain.evaluation` scores forecasters with **rolling-origin (temporal) backtests**.
There are no random splits anywhere, and no model is promoted automatically.

```bash
python -m supply_chain.evaluation.cli data/raw/online_retail_ii/online_retail_II.xlsx \
    --cache-dir data/interim --out-dir artifacts/evaluation --top-n 200
```

Outputs: `predictions.parquet` (every per-origin forecast with its actual),
`metrics.json`, `report.md`, `metrics_by_step.csv`.

## Metrics (`evaluation.metrics`)

| Metric | Definition | Undefined / edge behaviour |
|---|---|---|
| MAE | mean \|y − f\| (units per series-day) | `None` for empty input |
| RMSE | √mean (y − f)² | `None` for empty input |
| Bias | mean (f − y); > 0 = over-forecast | `None` for empty input |
| WAPE | Σ\|y − f\| / Σy | Σy = 0 → 0.0 if all errors are 0, else `None` |
| MASE | MAE / in-sample MAE of seasonal-naive (lag 7) over the 364 days ≤ cutoff | `None` when that scale is 0/undefined (all-zero, constant or too-short history); group MASE = mean over defined (series, cutoff) pairs, with `mase_defined_share` reported |

Inputs must be 1-D, equal length, finite, with non-negative actuals (`DataContractError`
otherwise).

## Backtest design (`evaluation.backtest`)

- Cutoffs: `last_cutoff − k·step_days`, k = 0…n_origins−1 (default: latest cutoff whose
  horizon fits in the data, 6 origins, 28-day step, 28-day horizon). Each cutoff + horizon
  must lie inside the data (`ConfigurationError` otherwise).
- Each model runs through `run_forecast`, which only sees history ≤ cutoff.
- Forecasts are joined one-to-one to actual units; every calendar day of the horizon is
  scored for every series with history at the cutoff (closed days included: actual 0).
- **Comparison integrity:** all models must be scored on exactly the same
  (series, cutoff, date) rows — checked; mismatch raises `DataContractError`.
- Summaries: overall, by model × step, by model × cutoff (product level), and total level
  (forecasts and actuals summed over series per day). `compare_to_baseline` reports MAE /
  RMSE ratios and WAPE difference vs the chosen baseline (default `seasonal_naive`).
- **Series selection without leakage:** the CLI ranks the top-N products only on sales up
  to the *first* cutoff (`selection_end`).

## Measured results — UCI Online Retail II (2026-10-15)

Run: `--top-n 200`, cutoffs 2011-06-24, 07-22, 08-19, 09-16, 10-14, 11-11 (all Fridays),
horizon 28, 200 series at every cutoff, 33,600 scored series-days per model. Dataset config
hash `6c2b35b2…`, source SHA-256 `bcbe73b3…`. Re-running produced a byte-identical report.

**Product level (stock_code × day):**

| Model | MAE | RMSE | WAPE | Bias | MASE | MAE ratio vs seasonal-naive |
|---|---|---|---|---|---|---|
| gradient_boosting | 28.98 | 86.47 | 1.014 | +0.55 | 0.979 | 0.844 |
| moving_average (28) | **28.52** | 86.75 | **0.998** | −1.44 | **0.763** | **0.830** |
| naive | 29.06 | 92.18 | 1.017 | −8.58 | 0.816 | 0.846 |
| seasonal_naive (7) | 34.35 | 111.45 | 1.202 | −1.11 | 0.923 | 1.000 |

**Total level (200 series summed per day):**

| Model | MAE | RMSE | WAPE | Bias | MASE |
|---|---|---|---|---|---|
| gradient_boosting | **1,918** | **2,699** | **0.336** | +109 | **0.627** |
| moving_average | 2,116 | 3,079 | 0.370 | −288 | 0.701 |
| naive | 2,440 | 3,605 | 0.427 | −1,716 | 0.804 |
| seasonal_naive | 2,621 | 3,668 | 0.459 | −222 | 0.861 |

Interpretation (of these measurements only):

- At the **product-day** level every method has WAPE ≈ 1 — errors are as large as demand
  itself, consistent with the lumpy demand found in Phase 04. The 28-day moving average is
  best by MAE, WAPE and MASE; gradient boosting is **not** better there (MAE ratio 0.844 vs
  0.830) and has the lowest bias.
- At the **total** level gradient boosting is best on every metric (WAPE 0.336 vs 0.370 for
  the moving average). It captures aggregate weekly/seasonal structure that does not help
  individual lumpy series.
- Seasonal-naive is the weakest model at both levels.
- Step-1 WAPE is 0.0 for all models because every cutoff is a Friday: step 1 is a Saturday,
  which the closed-weekday rule correctly predicts as closed. Errors grow with horizon
  (e.g. gradient boosting WAPE 1.00 at step 7 → 1.11 at step 28).

**No model is declared the winner for all uses.** Downstream inventory work (Phase 08) uses
these measured backtest errors to size uncertainty, and picks the forecast per use-case
explicitly.

## Limitations

- 6 origins over June–November 2011 only; results may differ in other seasons (the
  December peak is outside the evaluated windows).
- Top-200 products by pre-evaluation volume only; long-tail products are sparser.
- Demand is censored by availability, so "actual" is recorded orders, not true demand.
- Single run of each model per cutoff (deterministic); no confidence intervals on metric
  differences.
