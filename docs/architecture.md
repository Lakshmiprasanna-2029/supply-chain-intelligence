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

## Current modules (Phase 00)

| Module | Responsibility |
|---|---|
| `supply_chain.config.settings` | `Settings` (pydantic-settings, `SCI_` env prefix, `.env` support, frozen) and `load_settings()` which maps validation errors to `ConfigurationError` without echoing values. |
| `supply_chain.core.exceptions` | `SupplyChainError` base and `ConfigurationError`. |
| `supply_chain.core.logging` | `configure_logging()` installs exactly one handler on the `supply_chain` logger (text or JSON), leaving root/third-party loggers alone; `get_logger()` namespaces loggers. |

## Planned flow (later phases, not yet implemented)

Data source contracts → ingestion and quality reports → canonical demand dataset →
diagnostics → baseline and advanced forecasting → temporal backtesting → inventory
policies → constrained optimization → seeded scenario simulation → decision API with
lineage → Streamlit dashboard → hardening and release.

Each of these is delivered in its own phase branch; this document is updated as modules
become real.
