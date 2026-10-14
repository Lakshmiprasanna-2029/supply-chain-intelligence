# Canonical Demand Dataset

`supply_chain.datasets.build_demand_dataset(transactions, config)` turns validated
transaction lines (Phase 01) into a daily demand panel. Only observed source data is
used; operational inputs (stock on hand, lead times, costs, capacities) are **not** here
and are added later as a separate, explicitly synthetic scenario layer.

```bash
python -m supply_chain.datasets.cli data/raw/online_retail_ii/online_retail_II.xlsx \
    --cache-dir data/interim --out-dir data/processed/demand_all
```

Optional: `--start-date`, `--end-date`, `--top-n N --selection-end YYYY-MM-DD`,
`--country NAME` (repeatable).

## Demand definition

Demand = **gross units ordered** of merchandise per product per day. Rules applied in
order, each counted in `metadata.lines_excluded`:

| Step | Rule | Default | Why (Phase 02 evidence) |
|---|---|---|---|
| 1 | Stock codes upper-cased | on | 173 codes have case variants that would split one product |
| 2 | Lines outside `[start_date, end_date]` dropped | whole period | window selection |
| 3 | Invoices with a letter prefix (`C` cancellations, `A` adjustments) dropped | always | they are reversals, not demand; returns are not netted because cancellations cannot be reliably matched to the original sale |
| 4 | Quantity ≤ 0 dropped | always | 3,393 negative lines on regular invoices are write-offs |
| 5 | Unit price ≤ 0 dropped | always | 2,631 zero-price lines are samples/adjustments |
| 6 | Non-merchandise codes dropped (`^\d{5}[A-Za-z]*$` kept) | on | postage, fees, vouchers |
| 7 | Lines with quantity > `max_line_quantity` dropped | 10,000 | a handful of bulk/erroneous orders (e.g. 80,995 units) cancelled the same day; with cancellations excluded they would create false spikes |
| 8 | Country / stock-code subset | none | analysis scope |
| 9 | Exact duplicate lines (all values identical) dropped, first kept | on | 11.7k likely double entries; documented choice, configurable |

Daily aggregation per `(stock_code, date)`:

| Column | Definition | Unit |
|---|---|---|
| `units` | Σ quantity | units, int ≥ 0 |
| `revenue` | Σ quantity × unit_price | GBP |
| `n_lines`, `n_invoices` | line count, distinct invoices | count |
| `price_observed` | revenue / units on days with sales, else NaN | GBP/unit (realised average) |
| `price_last_observed` | forward-fill of `price_observed` within the series (past only) | GBP/unit |
| `is_trading_day` | the shop recorded *any* line that day | bool |

**Grain and missing-join policy.** Each series runs from the product's first sale in the
window (`series_start="first_sale"`, default) — or from the window start — to the window
end, one row per calendar day, with zero units on days without sales. Days when the shop
did not trade at all are kept with `is_trading_day=False` (units are always 0 there), so
models can distinguish "closed" from "no demand". Price is never invented: it is NaN on
zero-sale days and only carried forward from the past.

**Calendar** (`dataset.calendar`): every date in the window with `is_trading_day`,
`day_of_week` (Mon=0), `day_of_month`, ISO `week_of_year`, `month`, `year` — derived from
the date and the observed trading days only. No external holiday data is used.

**Products** (`dataset.products`): `stock_code`, most frequent description (ties:
alphabetical), `first_sale_date`, `total_units` (descriptive, whole window).

## Invariants (checked on every build → `DataContractError`)

Unique `(stock_code, date)`; sorted by `(stock_code, date)`; no date gaps inside a series;
units ≥ 0; all dates inside the calendar; no units on non-trading days.

## Leakage

Every row for date *d* depends only on lines dated ≤ *d* (tested by truncation
equivalence: a build on data cut at *T* equals the full build restricted to ≤ *T*). The
one exception is `top_n`: products are ranked by units up to `selection_end`. **For
backtests set `selection_end` on or before the first forecast origin**; leaving it empty
ranks on the whole window and is only appropriate for descriptive work.

## Metadata and reproducibility

`metadata.json` records dataset/package version, source file name and SHA-256, the full
config and its SHA-256 hash, line accounting (`lines_in = lines_used + Σ lines_excluded`
when no `top_n`), series/rows, date range, calendar and trading days, zero-demand share and
price coverage. No wall-clock timestamps are stored, so identical inputs give identical
outputs (tested, including shuffled input order). Files: `demand.parquet`,
`calendar.parquet`, `products.parquet`, `metadata.json`.

## Measured build on the verified source file (default config)

| Item | Value |
|---|---|
| Lines in / used | 1,044,848 / 1,003,207 |
| Excluded | cancellations/adjustments 19,171; non-positive qty 3,393; non-positive price 2,631; non-product codes 4,708; qty > 10,000: 7; exact duplicates 11,731 |
| Series / rows | 4,706 / 2,918,787 |
| Period | 2009-12-01 → 2011-12-09 (739 calendar days, 604 trading days) |
| Zero-demand share | 81.85 % of series-days |
| Build time | ~4 s from the parquet cache |

## Limitations

- Demand is orders received, not shipments, and is censored by availability: stock-outs
  are invisible in this data, so zero sales do not prove zero demand.
- Returns are excluded rather than netted.
- Mostly wholesale customers: a few large orders dominate many series.
