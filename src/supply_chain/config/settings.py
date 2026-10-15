"""Typed application settings.

Values come from (highest priority first) explicit keyword overrides, ``SCI_``-prefixed
environment variables, an optional ``.env`` file, then the defaults below. Paths are
resolved relative to the current working directory and never hardcode machine-specific
locations.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from supply_chain.core.exceptions import ConfigurationError

_VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class Environment(StrEnum):
    """Deployment context the code is running in."""

    LOCAL = "local"
    TEST = "test"
    CI = "ci"


class LogFormat(StrEnum):
    """Supported log output formats."""

    TEXT = "text"
    JSON = "json"


class Settings(BaseSettings):
    """Validated runtime settings for the whole package."""

    model_config = SettingsConfigDict(
        env_prefix="SCI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
    )

    environment: Environment = Environment.LOCAL
    log_level: str = Field(default="INFO", description="Standard library logging level name.")
    log_format: LogFormat = LogFormat.TEXT
    data_dir: Path = Field(default=Path("data"), description="Root for raw/interim data.")
    artifacts_dir: Path = Field(default=Path("artifacts"), description="Generated outputs.")
    random_seed: int = Field(default=42, ge=0, le=2**32 - 1)
    tracking_backend: Literal["none", "jsonl"] = Field(
        default="none", description="experiment tracking: disabled or local JSON lines"
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: object) -> str:
        if not isinstance(value, str):
            # ValueError (not TypeError) so pydantic reports it as a ValidationError.
            raise ValueError("log_level must be a string")
        level = value.strip().upper()
        if level not in _VALID_LOG_LEVELS:
            raise ValueError(f"log_level must be one of {', '.join(_VALID_LOG_LEVELS)}")
        return level

    @field_validator("data_dir", "artifacts_dir")
    @classmethod
    def _non_empty_path(cls, value: Path) -> Path:
        if str(value).strip() in {"", "."}:
            raise ValueError("directory setting must not be empty or '.'")
        return value


def load_settings(**overrides: Any) -> Settings:
    """Build :class:`Settings`, converting validation failures to :class:`ConfigurationError`.

    The error message lists offending field names but never echoes their values, so a
    misconfigured secret cannot leak into logs.
    """
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in err["loc"]) or "<root>" for err in exc.errors()})
        raise ConfigurationError(f"Invalid settings for: {', '.join(fields)}") from exc
