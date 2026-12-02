# Supply Chain Intelligence & Optimization

End-to-end, tested Python system for **retail demand forecasting, inventory policy,
constrained replenishment optimization and scenario simulation**, built on a real public
transaction dataset with strict provenance labelling: every number is marked as *measured*,
*calculated on synthetic inputs* or *simulated*.

- 14 phases, each with an implementation branch and an independent test-only branch
  ([docs/EXECUTION_STATUS.md](docs/EXECUTION_STATUS.md)); decisions in
  [docs/DECISIONS.md](docs/DECISIONS.md).
- Python 3.13, strict `mypy`, Ruff, pytest (unit, integration and release suites; QA
  suites on test branches), CI workflow.

## What it does

```
UCI Online Retail II (xlsx) -> validated ingestion -> data-quality report -> daily demand panel
  -> diagnostics -> baselines + gradient boosting -> rolling-origin backtests
  -> (R,S) inventory policy on a labelled scenario -> OR-Tools MIP vs baseline
  -> seeded stress simulation -> FastAPI decision API + Streamlit dashboard
```

| Area | Module | Highlights |
|---|---|---|
| Ingestion | `data` | column/type/key contracts, overlap-safe merge of the two yearly sheets, parquet cache keyed by file hash |
| Quality | `quality` | 22 severity-graded rules, JSON + Markdown reports |
| Demand dataset | `datasets` | causal daily panel, trading calendar, documented demand definition, metadata with config/source hashes |
| Diagnostics | `analysis` | Syntetos-Boylan demand classes, trend, weekday/month profile, price changes |
| Forecasting | `forecasting`, `features` | leakage-safe history extraction; naive, seasonal-naive, moving average; global Poisson gradient boosting on origin features |
| Evaluation | `evaluation` | MAE/RMSE/WAPE/MASE with explicit undefined cases; rolling-origin backtests; row-identity check across models |
| Inventory | `scenarios`, `inventory` | provenance-labelled operational contract; safety stock, ROP, order-up-to, fill-rate estimate |
| Optimization | `optimization` | OR-Tools SCIP MIP with MOQ, packs, budget, storage, supplier limits; status, objective reconciliation, constraint diagnostics |
| Simulation | `simulation` | common-random-number Monte Carlo of baseline vs optimized plans under stress cases and sensitivity sweeps |
| API / lineage | `services`, `api` | bounded schemas, `/api/v1` routes, error contract, lineage records, optional JSONL tracking |
| Dashboard | `dashboard` | Streamlit, presentation only, explicit empty/error states and labels |
| Demo | `pipeline` | `sci-demo`: every stage end to end with a labelled summary |

## Data

[UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) (CC BY 4.0;
Chen, D. 2012): invoice lines of a UK online gift retailer, 2009-12-01 to 2011-12-09. It is
used instead of the M5 dataset named in the original plan because M5 requires Kaggle
competition access that was not available (decision D-003). Like M5, it has **no on-hand
stock, lead-time, cost or capacity data**: all operational inputs come from an explicit
scenario, generated synthetically (seeded, assumptions recorded) unless you supply one.

The raw file is not in the repository. Download the zip from the UCI page and place
`online_retail_II.xlsx` at `data/raw/online_retail_ii/online_retail_II.xlsx`
(verified SHA-256 `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`).

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -c requirements/constraints.txt -e ".[dev,dashboard]"
```

Optional settings: `SCI_`-prefixed environment variables or `.env` (see
[.env.example](.env.example)).

## Reproducible demo

```bash
# whole pipeline on the real file (about 2 minutes on the reference machine)
sci-demo data/raw/online_retail_ii/online_retail_II.xlsx --work-dir artifacts/demo
# tiny version on the committed fixture (seconds; used in CI)
python -m supply_chain.pipeline tests/fixtures/online_retail_ii/sample.csv --work-dir artifacts/demo-small --small
```

Each stage is also its own CLI (`python -m supply_chain.<stage>.cli --help`): `data`,
`quality`, `datasets`, `analysis`, `evaluation`, `inventory`, `optimization`, `simulation`.

```bash
uvicorn supply_chain.api.main:app --host 127.0.0.1 --port 8000      # API docs at /docs
streamlit run src/supply_chain/dashboard/app.py --server.address 127.0.0.1
```

For the dashboard, set `SCI_DASHBOARD_DATASET=artifacts/demo/dataset` and
`SCI_ARTIFACTS_DIR=artifacts/demo` after running the demo.

## Results (measured on 2026-10-15 on the verified file)

**Data.** 1,044,848 validated lines (22,523 duplicated sheet-overlap lines removed); no
blocking quality errors; 10 warning rules triggered (e.g. 11,812 exact duplicate lines, 173
stock codes with letter-case variants). Demand panel: 4,706 products, 2,918,787
product-days, 81.9 % zero-demand days; 79 % of products are "lumpy" (Syntetos-Boylan).

**Forecast evaluation**: rolling origin, 6 cutoffs (2011-06-24 to 2011-11-11), 28-day
horizon, top 200 products selected on sales **before** the first cutoff, 33,600 product-days
per model.

| Model | Product-level WAPE | MAE ratio vs seasonal-naive | Total-level WAPE |
|---|---|---|---|
| Moving average (28 d) | **0.998** | **0.830** | 0.370 |
| Gradient boosting (Poisson) | 1.014 | 0.844 | **0.336** |
| Naive | 1.017 | 0.846 | 0.427 |
| Seasonal naive (7 d) | 1.202 | 1.000 | 0.459 |

Product-day demand is so lumpy that every model's error is about as large as demand itself;
the moving average is best per product, gradient boosting is best for the aggregate. Details
and caveats: [docs/forecast_evaluation.md](docs/forecast_evaluation.md).

**Inventory, optimization, simulation** (SYNTHETIC operational inputs, seed 42, top 50
products, as of 2011-12-09). These are calculated estimates and simulated outcomes, not
observations:

- The (R,S) baseline wants Â£63,150 of orders for 49 items, breaking the synthetic Â£30,188
  cycle budget and the storage capacity.
- The MIP returns **OPTIMAL** within every constraint: Â£30,187 spend on 10 items.
- Simulated fill rate of the valid optimized plan: 0.659 (base), 0.559 (+20 % demand), 0.573
  (lead time x2); budget sweep x0.5 / x1 / x2 gives 0.616 / 0.659 / 0.811. The infeasible
  baseline would reach 0.835 only by ignoring the constraints.

## Quality checks

```bash
python -m pytest -q
ruff check .
ruff format --check .
mypy src
python -m build
```

Last local run: **348 passed** (Python 3.13, Windows 11, 2026-11-19).

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the same commands plus the
fixture demo. Independent QA suites live on the `phase/test-*` branches (`tests/qa/`).

## Documentation

[architecture](docs/architecture.md) Â· [data contracts](docs/data_contracts.md) Â·
[data quality](docs/data_quality.md) Â· [demand dataset](docs/demand_dataset.md) Â·
[diagnostics](docs/exploratory_analysis.md) Â· [baselines](docs/forecasting_baselines.md) Â·
[advanced forecasting](docs/advanced_forecasting.md) Â·
[evaluation](docs/forecast_evaluation.md) Â· [inventory](docs/inventory_policy.md) Â·
[optimization](docs/optimization_model.md) Â· [simulation](docs/scenario_simulation.md) Â·
[API](docs/api.md) Â· [dashboard](docs/dashboard.md)

## Limitations

- Orders are not true demand (stock-outs are invisible); returns are excluded, not netted.
- Operational inputs are synthetic; inventory, optimization and simulation results only
  illustrate the method.
- Normal-approximation safety stock is rough for lumpy demand (flagged per item).
- Single location, single replenishment cycle; no holiday calendar.
- API and dashboard are local tools: no authentication, not deployed.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Data file not found` | download the UCI zip and extract to `data/raw/online_retail_ii/` |
| First run is slow | Excel parsing takes about 40 s; `--cache-dir data/interim` reuses the parquet cache |
| Interpreter crash importing OR-Tools with `-W error` | OR-Tools' SWIG warnings must not be errors; the pytest config ignores exactly those (on the command line put `-W error` before `-W "ignore:builtin type:DeprecationWarning"`) |
| Dashboard shows "No ... available yet" | run the CLI named in the message (or the demo) and set `SCI_ARTIFACTS_DIR` |
| Optimization returns `INFEASIBLE` | the scenario cannot satisfy its constraints (e.g. storage already full); inspect `constraints` in the result |

## License

Code: MIT (see [LICENSE](LICENSE)). Data: CC BY 4.0 (UCI Online Retail II, Chen 2012).







## Supplier Intelligence Extension

The Supplier Intelligence module evaluates supplier delivery reliability using purchase-order and delivery history.

### Features

- **CSV ingestion:** Load purchase-order and supplier-delivery records from separate CSV files.
- **Data validation:** Validate required fields, unique purchase-order IDs, supplier references, delivery dates, and received quantities.
- **Performance analytics:** Calculate on-time delivery rate, average delivery delay, fulfilment rate, pending orders, and quantity shortfall.
- **Reliability scoring:** Calculate a weighted supplier score from 0 to 100.
- **Supplier ranking:** Rank suppliers by reliability and identify suppliers with insufficient delivery history.
- **API integration:** Expose supplier intelligence through a validated FastAPI endpoint.
- **Lineage tracking:** Record input provenance and calculation metadata.

### Reliability Scoring

The supplier reliability score uses three weighted components:

| Metric              | Weight |
| ------------------- | -----: |
| On-time delivery    |    40% |
| Quantity fulfilment |    35% |
| Delivery delay      |    25% |

Supplier ratings are assigned using the following thresholds:

- Excellent: 85â€“100
- Good: 70â€“84.99
- Average: 50â€“69.99
- Poor: Below 50
- Insufficient data: No completed deliveries

These are configurable-style heuristic scoring assumptions, not industry-certified benchmarks.

### API Endpoint

`POST /api/v1/suppliers/intelligence`

The endpoint accepts purchase-order and delivery records and returns supplier performance metrics, reliability scores, rankings, and lineage metadata.

### Data Requirements

Two CSV files are used:

**Purchase orders CSV**

Required columns:

- `order_id`
- `supplier_id`
- `order_date`
- `promised_date`
- `ordered_quantity`
- `unit_cost`

**Supplier deliveries CSV**

Required columns:

- `order_id`
- `actual_delivery_date`
- `received_quantity`

The current implementation supports one consolidated delivery record per purchase order. Pending orders are excluded from completed-delivery performance calculations.

### Important Assumptions

- Supplier performance is calculated from user-provided historical records.
- Reliability scores are rule-based estimates, not machine-learning predictions.
- Suppliers without completed deliveries are marked as having insufficient data.
- Supplier reliability insights do not automatically modify procurement quantities or optimization decisions.

### Testing

The extension includes unit tests for performance calculations, reliability scoring, recommendation enrichment, and CSV ingestion, along with API integration tests.

The complete project test suite passes: **371 tests**.

## System Architecture

```mermaid
flowchart TD
    A["UCI Online Retail II Dataset"] --> B["Data Ingestion"]
    B --> C["Data Quality Validation"]
    C --> D["Demand Dataset"]
    D --> E["Demand Diagnostics"]
    D --> F["Forecasting Models"]
    F --> G["Rolling-Origin Evaluation"]
    G --> H["Inventory Policy"]
    H --> I["OR-Tools Procurement Optimization"]
    I --> J["Monte Carlo Simulation"]

    K["Supplier Purchase Orders CSV"] --> L["Supplier Data Validation"]
    M["Supplier Deliveries CSV"] --> L
    L --> N["Supplier Performance Analytics"]
    N --> O["Reliability Scoring and Ranking"]
    O --> P["Recommendation Enrichment"]

    J --> Q["FastAPI Decision Services"]
    P --> Q
    Q --> R["REST API"]
    R --> S["Streamlit Dashboard"]
```

The supplier intelligence module enriches recommendations with supplier performance information without changing optimized order quantities.
## Application Screenshots

### Streamlit Dashboard

![Supply Chain Intelligence Dashboard](docs/images/dashboard.png)

### FastAPI Swagger Documentation

![FastAPI API Documentation](docs/images/api_image.png)