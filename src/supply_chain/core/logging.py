"""Idempotent logging configuration for the ``supply_chain`` logger hierarchy.

Only the package logger is configured; the root logger and third-party loggers are left
untouched so the library behaves well when embedded in other applications.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import TextIO

from supply_chain.config.settings import LogFormat
from supply_chain.core.exceptions import ConfigurationError

PACKAGE_LOGGER_NAME = "supply_chain"
_HANDLER_MARKER = "_supply_chain_handler"
_TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class JsonFormatter(logging.Formatter):
    """Render each record as a single JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, sort_keys=True)


def _resolve_level(level: str | int) -> int:
    if isinstance(level, int):
        return level
    resolved = logging.getLevelNamesMapping().get(level.strip().upper())
    if resolved is None:
        raise ConfigurationError(f"Unknown log level: {level!r}")
    return resolved


def configure_logging(
    level: str | int = "INFO",
    log_format: LogFormat = LogFormat.TEXT,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Configure the package logger and return it.

    Calling this repeatedly replaces the previously installed package handler instead of
    stacking duplicates, so repeated CLI/test invocations never double-log.
    """
    logger = logging.getLogger(PACKAGE_LOGGER_NAME)
    logger.setLevel(_resolve_level(level))
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            logger.removeHandler(handler)
            handler.close()

    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    formatter: logging.Formatter = (
        JsonFormatter() if log_format is LogFormat.JSON else logging.Formatter(_TEXT_FORMAT)
    )
    handler.setFormatter(formatter)
    setattr(handler, _HANDLER_MARKER, True)
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a logger inside the package hierarchy (``supply_chain.<name>``)."""
    if not name or name == PACKAGE_LOGGER_NAME:
        return logging.getLogger(PACKAGE_LOGGER_NAME)
    if name.startswith(f"{PACKAGE_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{PACKAGE_LOGGER_NAME}.{name}")
