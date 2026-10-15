# Architecture

## Principles

- **src layout**, single importable package `supply_chain`, strict typing (`mypy --strict`).
- **Domain logic is separate from I/O and presentation.** Loaders read files, pure functions
  transform data, and future API/dashboard layers only call tested services.
- **Explicit errors.** All deliberate failures derive from
  `supply_chain.core.exceptions.SupplyChainError`.
- **Provenance first.** Real source data, calculated values and synthetic/simulated values
  are kept apart and labelled.
- **Deterministic tests** with small handcrafted fixtures; no network, no full datasets.

## Current modules

| Module | Phase | Responsibility |
|---|---|---|
| `supply_chain.config.settings` | 00 | `Settings` (pydantic-settings, `SCI_` env prefix, `.env` support, frozen) and `load_settings()` which maps validation errors to `ConfigurationError` without echoing values. |
| `supply_chain.core.exceptions` | 00/01 | `SupplyChainError` base; `ConfigurationError`; `DataError` → `DataFileError`, `DataContractError`. |
| `supply_chain.data.contracts` | 01 | Source→canonical column map, invoice pattern, contract version. |
| `supply_chain.data.ingestion` | 01 | `read_source_parts` (I/O), `ingest_parts` (pure validation/canonicalisation), `load_transactions` (+ parquet cache), `IngestionSummary`. |
| `supply_chain.quality` | 02 | 22 severity-graded rules (`checks.py`), `QualityReport` with deterministic JSON/Markdown (`report.py`), CLI with exit code 1 on blocking errors. |
| `supply_chain.datasets` | 03 | `DemandConfig` + `build_demand_dataset`: causal line filters → daily aggregation → dense per-product grid with trading calendar, price carried forward, invariants, metadata (config hash, source hash, line accounting), parquet save/load, CLI. |
| `supply_chain.analysis` | 04 | Pure diagnostics: per-series summary with Syntetos–Boylan pattern, weekly trend and YoY, weekday/month profile, price changes, hierarchy reconciliation; JSON/Markdown summary and CLI. |
| `supply_chain.forecasting` | 05 | `build_history` (sole panel reader, rows ≤ cutoff), `Forecaster` ABC, `run_forecast` (validation, clipping, closed-weekday rule, metadata), baselines `Naive`, `SeasonalNaive`, `MovingAverage`. |
| `supply_chain.features` | 06 | Origin features from cumulative sums (rows ≤ origin + target calendar), `training_examples` with all targets ≤ cutoff. |
| `supply_chain.forecasting.gbm` | 06 | `GradientBoostingForecaster`: global Poisson HGB, train-only temporal tuning, sparse-series fallback, run info. |
| `supply_chain.evaluation` | 07 | Metrics with explicit undefined cases, rolling-origin `run_backtest` with row-identity check across models, product/total/step/cutoff summaries, baseline comparison, JSON/Markdown report, leakage-safe CLI (top-N ranked up to the first cutoff). |
| `supply_chain.scenarios` | 08 | `OperationalScenario`/`ItemOperations` contract with provenance, JSON loading, seeded synthetic generator. |
| `supply_chain.inventory` | 08 | Pure policy formulas, history-based demand estimates, (R, S) recommendations with risk flags, inventory projection, CLI. |
| `supply_chain.optimization` | 09 | Solver-independent contracts, `evaluate_plan` (independent constraint/objective checks), `run_baseline`, `optimize` (OR-Tools SCIP), request builder, comparison, CLI. |
| `supply_chain.simulation` | 10 | Stress cases, common-random-number Monte-Carlo of baseline vs optimized plans, sensitivity sweeps, CLI; all outputs labelled simulated. |
| `supply_chain.services` | 11 | Bounded pydantic request schemas, `DecisionService` facade over all domain modules, lineage records, optional JSONL tracking. |
| `supply_chain.api` | 11 | FastAPI app factory, versioned routes, unified error contract; ASGI entry `supply_chain.api.main:app`. |
| `supply_chain.dashboard` | 12 | Streamlit app (presentation only) and adapters with ok/missing/error load states; forecasts via `DecisionService`. |
| `supply_chain.pipeline` | 13 | `sci-demo`: reproducible end-to-end run through every stage CLI with a labelled summary. |
| `supply_chain.data.cli` | 01 | `python -m supply_chain.data.cli <file>` prints the ingestion summary. |
| `supply_chain.core.logging` | 00 | `configure_logging()` installs exactly one handler on the `supply_chain` logger (text or JSON), leaving root/third-party loggers alone; `get_logger()` namespaces loggers. |

## Flow (all phases implemented)

Data source contracts → ingestion and quality reports → canonical demand dataset →
diagnostics → baseline and advanced forecasting → temporal backtesting → inventory
policies → constrained optimization → seeded scenario simulation → decision API with
lineage → Streamlit dashboard → hardening and release.

Each stage was delivered on its own phase branch (see EXECUTION_STATUS.md).
