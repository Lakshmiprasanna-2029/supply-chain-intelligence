# Data Quality

`supply_chain.quality` runs reusable rules over canonical transaction lines produced by
`supply_chain.data` ingestion (see [data_contracts.md](data_contracts.md)) and returns a
`QualityReport`.

```bash
python -m supply_chain.quality.cli data/raw/online_retail_ii/online_retail_II.xlsx \
    --cache-dir data/interim --out-dir artifacts/quality
```

Writes `quality_report.json` (machine-readable) and `quality_report.md` (human-readable).
Exit code `0` = no blocking errors, `1` = blocking errors, `2` = file unreadable / contract
violation.

## Severity model

| Severity | Meaning | Blocking |
|---|---|---|
| `error` | Data must not be used downstream until fixed. | yes |
| `warning` | Usable, but needs an explicit handling decision (made in Phase 03). | no |
| `info` | Descriptive fact relevant to interpretation. | no |

Every result carries `affected`, `population` and `unit` (`rows`, `day_gaps`,
`calendar_days`, `datasets`), optional numeric `details`, and up to five lineage
references `source_part:source_row`. Results never contain record values. Reports are
ordered by severity then rule id, so output is deterministic for the same data regardless
of row order. Rules never modify their input.

## Rules

| Rule id | Severity | Check | Why it matters |
|---|---|---|---|
| `schema.non_empty` | error | at least one row | nothing to model |
| `schema.required_values` | error | no nulls in invoice, stock_code, quantity, invoice_ts, unit_price, country | guards frames not produced by ingestion |
| `keys.unique_source_row` | error | `(source_part, source_row)` unique | lineage key; duplicates mean a bad merge |
| `range.finite_price` | error | `unit_price` finite | arithmetic safety |
| `dates.expected_period` | error | timestamps within 2009-12-01 … 2011-12-10 (configurable) | detects wrong file / parsing errors |
| `keys.exact_duplicate_lines` | warning | identical line repeated (extra copies counted) | possible double entry vs genuine repeated scan |
| `range.zero_quantity` | warning | quantity ≠ 0 | meaningless lines |
| `range.extreme_quantity` | warning | \|quantity\| ≤ 10,000 | known bulk-order/error outliers distort demand |
| `range.negative_price` | warning | unit_price ≥ 0 | bad-debt adjustments |
| `range.zero_price_sale` | warning | positive qty has positive price | free/sample/adjustment lines |
| `consistency.cancellation_sign` | warning | `C` invoices have negative qty | sign convention |
| `consistency.negative_quantity_outside_cancellation` | warning | negative qty only on `C` invoices | stock write-offs recorded as lines |
| `consistency.invoice_single_timestamp` | warning | one timestamp per invoice | invoices spanning a minute boundary |
| `identifiers.stock_code_case_variants` | warning | one letter-case spelling per code | `85049a` vs `85049A` would split a product's demand |
| `referential.returns_without_sale` | warning | returned codes have a sale in the data | returns of items sold before the period |
| `dates.trading_gaps` | warning | gaps between trading days ≤ 7 days | seasonal closures affect calendars and lags |
| `dates.calendar_coverage` | warning | trading days ≥ 60 % of calendar span | sparse calendars break daily models |
| `completeness.customer_id` | info | customer_id present | guest / unregistered sales |
| `completeness.description` | info | description present | |
| `identifiers.non_product_codes` | info | code matches `^\d{5}[A-Za-z]*$` | postage, fees, vouchers are not merchandise demand |
| `identifiers.single_description` | info | one description per code | naming drift |
| `prices.dispersion` | info | positive sale prices vary ≤ 10× per code | wholesale/retail price tiers, errors |

Thresholds live in `QualityConfig` (validated on construction).

## Observed results on the verified source file

`online_retail_II.xlsx`, SHA-256 `bcbe73b3…2df2e980`, after ingestion (1,044,848 lines).
Measured on 2026-10-14 with contract v1:

- **No blocking errors** (all 5 error rules pass); 7/22 rules pass overall.
- Warnings: 11,812 exact duplicate lines; 3,393 negative-quantity lines outside
  cancellations; 1 positive-quantity cancellation line; 83 invoices (5,756 lines) with
  more than one timestamp; 173 stock codes (65,604 lines) with letter-case variants;
  11 lines with \|quantity\| > 10,000; 5 negative prices; 2,631 zero-price sales;
  354 return lines (320 codes) without a sale in the period; 2 trading gaps > 7 days
  (longest 12 days, starting 2009-12-23 — Christmas closures).
- Calendar coverage passes: 604 trading days of 739 (81.7 %); every weekday has some
  trading (Saturdays very rarely).
- Info: 235,287 lines without customer; 4,275 without description; 62 non-product codes
  (5,992 lines); 1,214 codes with several descriptions; 311 codes with > 10× price spread.

These figures are measured counts, not estimates. Handling decisions (case folding,
excluding non-product codes, cancellations, duplicates) belong to the demand dataset
definition in Phase 03 and are documented there.

## Limitations

- Rules check internal consistency only; there is no external ground truth.
- "Exact duplicate" cannot distinguish double entry from two genuine identical scans.
- Thresholds are heuristics chosen for this dataset and documented above.
