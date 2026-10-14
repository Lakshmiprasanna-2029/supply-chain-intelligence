# Exploratory Demand Analysis

`supply_chain.analysis` provides pure, reusable diagnostics over the demand panel
(`docs/demand_dataset.md`). Calculations are separate from presentation; no plotting
library is added (charts arrive with the dashboard in Phase 12, built on these functions).

```bash
python -m supply_chain.analysis.cli data/processed/demand_all --out-dir artifacts/analysis
```

Writes `summary.json`, `summary.md` and `series_summary.csv`.

**Interpretation is descriptive, not causal.** A weekday or month effect describes when
orders arrived in this sample; it does not show that the weekday causes demand.

## Functions

| Function | Output | Definitions |
|---|---|---|
| `series_summary(demand)` | one row per series | `trading_days` (shop open), `sale_days`, `total_units`, `mean_units_per_trading_day`, `zero_share` = 1 − sale_days/trading_days, `adi` = trading_days/sale_days (∞ if no sales), `cv2` = var₀/mean² of non-zero daily units, `pattern`, first/last sale date, median observed price |
| `classify_pattern(adi, cv2)` | `DemandPattern` | Syntetos–Boylan–Croston cut-offs ADI 1.32, CV² 0.49 → smooth / erratic / intermittent / lumpy; non-finite inputs → `no_demand` |
| `pattern_counts(summary)` | dict | series per pattern, zero-filled |
| `trend_summary(demand, freq="W-SUN")` | `TrendSummary` | calendar frequencies only (`D`, `W-xxx`, `MS`/`ME`, `QS`, ...; fixed multi-day spans such as `7D` raise `ConfigurationError`); total units per period with nominal start/end and completeness flag, OLS slope and mean over complete periods, YoY growth for complete calendar months |
| `calendar_profile(demand)` | dict of frames | units, distinct trading days, units per trading day and share by weekday and by month (trading days only) |
| `price_change_summary(demand)` | per series | days with observed price, changes between consecutive observations (relative tolerance 1e-9), change share, median absolute relative change |
| `hierarchy_totals(demand)` | `HierarchyTotals` | total → product and daily totals; `reconciled` is true when all levels sum to the same total |

Edge cases (tested): empty panels return empty frames / `None` statistics; all-zero
series get `adi=∞`, `cv2=NaN`, `no_demand`; constant series have `cv2=0`; partial
first/last periods are excluded from slope and mean.

The available hierarchy in Online Retail II is **total → product** (country is a
transaction attribute and can be analysed by building a country-filtered panel). There is
no category/store hierarchy as in M5.

## Measured results — full default panel (2009-12-01 … 2011-12-09)

From `artifacts/analysis/summary.json`, generated 2026-10-14 on dataset config hash
`2f989025…` (source SHA-256 `bcbe73b3…`):

| Statistic | Value |
|---|---|
| Series / rows / units | 4,706 / 2,918,787 / 10,962,268 |
| Hierarchy reconciled | yes |
| Demand patterns | lumpy 3,736 · intermittent 655 · erratic 312 · smooth 3 |
| Median zero share (trading days) | 84.2 % |
| Median ADI | 6.32 trading days |
| Top-10 products' share of units | 7.2 % |
| Weekly units (104 complete weeks) | mean 102,439; OLS slope +314 units/week |
| Weekday share of units | Mon 18.3 %, Tue 18.8 %, Wed 17.7 %, Thu 21.1 %, Fri 14.6 %, Sat 0.05 %, Sun 9.4 % |
| YoY growth (complete months, 2010-12 … 2011-11) | between −22.0 % (Feb 2011) and +18.3 % (Jul 2011) |
| Series with at least one price change | 4,239 (median change share 44 %) |

**Implications for the next phases (descriptive):** almost every product is lumpy or
intermittent, so naive daily point forecasts will have large relative errors; metrics must
handle zero-heavy series (Phase 07), and aggregation (e.g. weekly or top-volume subsets)
deserves explicit comparison. The near-zero Saturday share and the Christmas closures make
the trading calendar an essential feature.

## Limitations

- Statistics describe recorded orders, which are censored by availability (stock-outs are
  not visible).
- The price "change" measure uses realised average prices, which also move with customer
  mix and quantity discounts, not only list-price changes.
