"""Lineage records and optional experiment tracking.

A :class:`LineageRecord` ties an output to its exact inputs: a SHA-256 fingerprint of the
canonical request payload, the configuration/model parameters, the package version and the
provenance of operational inputs. ``run_id`` is derived from those fields only (no clock),
so identical requests get identical ids; ``created_at`` is informational.

Tracking is **off by default** (:class:`NullTracker`). :class:`JsonlTracker` appends one
JSON line per run to a local file. MLflow is intentionally not wired in: it is not a
project dependency, and enabling an unavailable backend raises ``ConfigurationError``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import supply_chain
from supply_chain.core.exceptions import ConfigurationError


def fingerprint(payload: Any) -> str:
    """SHA-256 of the canonical JSON of ``payload`` (sorted keys, ISO dates)."""
    text = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class LineageRecord:
    kind: str
    input_fingerprint: str
    config: dict[str, Any]
    inputs_provenance: str
    value_type: str
    package_version: str = supply_chain.__version__
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    run_id: str = ""

    def __post_init__(self) -> None:
        if not self.run_id:
            identity = {
                "kind": self.kind,
                "input_fingerprint": self.input_fingerprint,
                "config": self.config,
                "inputs_provenance": self.inputs_provenance,
                "package_version": self.package_version,
            }
            object.__setattr__(self, "run_id", fingerprint(identity)[:16])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Tracker(Protocol):
    enabled: bool

    def log_run(self, record: LineageRecord, metrics: dict[str, Any]) -> None: ...


class NullTracker:
    """Default: tracking disabled, nothing is written anywhere."""

    enabled = False

    def log_run(self, record: LineageRecord, metrics: dict[str, Any]) -> None:
        del record, metrics  # tracking disabled: intentionally discarded


class JsonlTracker:
    """Append-only local JSON-lines run log."""

    enabled = True

    def __init__(self, path: Path) -> None:
        self.path = path

    def log_run(self, record: LineageRecord, metrics: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(
            {"lineage": record.to_dict(), "metrics": metrics}, sort_keys=True, default=str
        )
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def make_tracker(backend: str, directory: Path) -> Tracker:
    """Factory for configured tracking backends: ``none`` (default) or ``jsonl``."""
    if backend == "none":
        return NullTracker()
    if backend == "jsonl":
        return JsonlTracker(directory / "runs.jsonl")
    raise ConfigurationError(
        f"Unsupported tracking backend {backend!r}; supported: 'none', 'jsonl' "
        "(MLflow is not installed in this project)"
    )
