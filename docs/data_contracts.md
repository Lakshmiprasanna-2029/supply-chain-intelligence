# Data Contracts — UCI Online Retail II

## Source

| Item | Value |
|---|---|
| Dataset | Online Retail II, UCI Machine Learning Repository |
| URL | https://archive.ics.uci.edu/dataset/502/online+retail+ii |
| Licence | CC BY 4.0 (attribution: Chen, D. (2012). UCI Machine Learning Repository) |
| File | `online_retail_II.xlsx` (two worksheets: `Year 2009-2010`, `Year 2010-2011`) |
| Verified SHA-256 | `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980` (45,622,278 bytes) |
| Grain | One invoice line of a UK-based, mostly wholesale online gift retailer |

Why not M5: see decision D-003 in [DECISIONS.md](DECISIONS.md). The file is **not**
committed; tests use the handcrafted fixture `tests/fixtures/online_retail_ii/sample.csv`.

## Setup

1. Download the zip from the UCI page above.
2. Extract `online_retail_II.xlsx` to `data/raw/online_retail_ii/online_retail_II.xlsx`
   (`data/` is git-ignored).
3. Validate and cache:

```bash
python -m supply_chain.data.cli data/raw/online_retail_ii/online_retail_II.xlsx --cache-dir data/interim
```

The first run parses Excel (~40 s on the reference machine); later runs reuse the parquet
cache (~1.5 s). A CSV export with the same header is also accepted.

## Source → canonical columns

| Source | Canonical | Type | Nulls | Rule |
|---|---|---|---|---|
| `Invoice` | `invoice` | string | no | `^[A-Z]?\d+$`; prefix `C` = cancellation, `A` = bad-debt adjustment |
| `StockCode` | `stock_code` | string | no | stripped; read as text so `85123A`/`10002` keep exact form |
| `Description` | `description` | string | yes | stripped; blank → null |
| `Quantity` | `quantity` | int64 | no | must be integral; negative allowed (returns/cancellations) |
| `InvoiceDate` | `invoice_ts` | datetime64[us], naive | no | Excel datetime or ISO-8601 text; timezone-aware values rejected |
| `Price` | `unit_price` | float64 (GBP per unit) | no | finite; negative allowed (adjustments) |
| `Customer ID` | `customer_id` | Int64 | yes | when present: integral and > 0 |
| `Country` | `country` | string | no | stripped |
| — | `source_part` | string | no | worksheet name or CSV stem (lineage) |
| — | `source_row` | int64 | no | 1-based data row within the part (lineage) |

Column headers are matched after trimming whitespace. Unknown extra columns are ignored
and listed in the summary (`parts[].ignored_columns`).

## Contract rules (blocking — raise `DataContractError`)

1. File exists, is a file, and has suffix `.xlsx` or `.csv` (`DataFileError` otherwise,
   also for unreadable/corrupt files).
2. Every part has all eight source columns and at least one row.
3. Per-column type/null rules in the table above. All violations across all parts are
   reported together, with counts and up to five data-row numbers — never values.
4. **Part overlap.** Parts are ordered by first timestamp. Each part is compared with all
   rows kept from earlier parts over the *intersection* of their time ranges; rows there
   must be identical as a multiset, and the later part's copy is dropped. Otherwise
   ingestion fails rather than guessing. (Real file: the two sheets
   both contain 2010-12-01…2010-12-09 — 22,523 identical lines, dropped once.)
5. **Invoice header consistency (join identifiers).** Every invoice has exactly one
   `customer_id` (or consistently none) and one `country`.

Not blocking at this stage (reported as counts, assessed in Phase 02): exact duplicate
lines, cancellations, negative quantities, non-product stock codes, missing customers and
descriptions, multiple timestamps per invoice.

## Ingestion summary

`IngestionSummary` (JSON via `to_json()`, stable key order) contains: source name and
SHA-256, contract version, per-part rows read/kept, overlap rows dropped, total rows,
first/last timestamp, distinct invoices/stock codes/customers/countries, and counts of
cancellation, adjustment, negative-quantity, missing-customer, missing-description and
exact-duplicate lines.

Observed on the verified file (contract v1):

| Metric | Value |
|---|---|
| Rows kept | 1,044,848 (525,461 + 519,387) |
| Overlap rows dropped | 22,523 |
| Period | 2009-12-01 07:45 → 2011-12-09 12:50 |
| Invoices / stock codes / customers / countries | 53,628 / 5,304 / 5,942 / 43 |
| Cancellation lines / adjustment lines | 19,165 / 6 |
| Negative-quantity lines | 22,557 |
| Missing customer / description | 235,287 / 4,275 |
| Exact duplicate lines | 11,812 |

## Caching

`load_transactions(path, cache_dir=...)` stores the validated table as
`transactions-<sha16>-v<CONTRACT_VERSION>.parquet` plus a summary JSON. A cache is reused
only when both the file hash and contract version match; writes go through a temporary
file and an atomic rename.

## Limitations

- The data has **no inventory, supplier, lead-time, cost or capacity fields**; those are
  modelled later as an explicitly synthetic scenario layer.
- `unit_price` is the realised transaction price, not a list price published in advance.
- Timestamps are naive local (UK) times as delivered by the source.
