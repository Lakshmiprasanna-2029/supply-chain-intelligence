"""ASGI entry point configured from settings (tracking backend and directory).

Local use only, e.g. ``uvicorn supply_chain.api.main:app --host 127.0.0.1 --port 8000``.
"""

from __future__ import annotations

from supply_chain.api.app import create_app
from supply_chain.config.settings import load_settings
from supply_chain.core.logging import configure_logging
from supply_chain.services.lineage import make_tracker

_settings = load_settings()
configure_logging(_settings.log_level, _settings.log_format)
app = create_app(
    tracker=make_tracker(_settings.tracking_backend, _settings.artifacts_dir / "tracking")
)
