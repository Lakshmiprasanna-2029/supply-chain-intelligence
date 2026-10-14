# Supply Chain Intelligence & Optimization

A typed Python project for demand forecasting, inventory intelligence and constrained
replenishment optimization, built phase by phase with tests and documented assumptions.

> **Status:** Phase 00 (foundation) only. Data ingestion, forecasting, inventory,
> optimization, simulation, API and dashboard are **not implemented yet**. See
> [docs/EXECUTION_STATUS.md](docs/EXECUTION_STATUS.md).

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
tests/unit/            unit tests
docs/                  architecture, decisions and execution status
```

See [docs/architecture.md](docs/architecture.md) for the planned architecture.
