"""HTTP API (FastAPI). Run locally: ``uvicorn supply_chain.api.main:app``."""

from supply_chain.api.app import API_PREFIX, create_app

__all__ = ["API_PREFIX", "create_app"]
