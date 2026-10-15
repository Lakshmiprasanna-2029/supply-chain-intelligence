# Supply Chain Intelligence & Optimization

A typed Python project for demand forecasting, inventory intelligence and constrained
replenishment optimization, built phase by phase with tests and documented assumptions.

> **Status:** Phases 00–05 (foundation, validated ingestion, data quality reports,
> canonical daily demand dataset, exploratory diagnostics, baseline and gradient-boosting
> forecasters, rolling-origin evaluation, inventory policies on labelled scenarios,
> constrained replenishment optimization, seeded scenario simulation, decision API with
> lineage, Streamlit dashboard). Production hardening (CI, release docs) inventory, optimization, simulation, API and dashboard are **not
> implemented yet**. See [docs/EXECUTION_STATUS.md](docs/EXECUTION_STATUS.md).

## Data

Source data is [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii)
(CC BY 4.0), used instead of M5 — see [docs/DECISIONS.md](docs/DECISIONS.md) (D-003).
Download it manually, place `online_retail_II.xlsx` in `data/raw/online_retail_ii/`, then:

```bash
python -m supply_chain.data.cli data/raw/online_retail_ii/online_retail_II.xlsx --cache-dir data/interim
```

Details and the full column contract: [docs/data_contracts.md](docs/data_contracts.md).

## Requirements

- Python 3.13+
- Git

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Configuration is read from `SCI_`-prefixed environment variables or a local `.env` file;
see [.env.example](.env.example). Never commit `.env`.

## Quality checks

```bash
python -m pytest
ruff check .
ruff format --check .
mypy src
git diff --check
```

## Layout

```
src/supply_chain/
  config/settings.py   typed settings (pydantic-settings)
  core/exceptions.py   exception hierarchy
  core/logging.py      idempotent package logging
  data/                Online Retail II ingestion contracts, parquet cache, CLI
  quality/             data quality rules, JSON/Markdown reports, CLI
  datasets/            canonical daily demand panel, calendar, products, CLI
  analysis/            descriptive demand diagnostics (intermittency, trend, calendar)
  features/            leakage-safe origin features for direct multi-horizon models
  forecasting/         forecaster interface, leakage-safe history, baselines, gradient boosting
  evaluation/          metrics (MAE/RMSE/WAPE/MASE), rolling-origin backtests, reports
  scenarios/           provenance-labelled operational inputs, seeded synthetic generator
  inventory/           safety stock, reorder point, order-up-to, recommendations
  optimization/        OR-Tools MIP vs baseline with solver status and constraint checks
  simulation/          seeded stress scenarios and sensitivity sweeps (simulated outputs)
  services/            web-independent decision services, schemas, lineage, tracking
  api/                 FastAPI /api/v1 routes and error contract
  dashboard/           Streamlit app + artifact adapters (presentation only)
tests/unit/            unit tests
tests/integration/     file-based tests on handcrafted fixtures
tests/qa/              independent test-phase suites (on phase/test-* branches)
docs/                  architecture, decisions and execution status
```

See [docs/architecture.md](docs/architecture.md) for the planned architecture.
