"""Quality report model: per-rule results with severities and stable serialisation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    """How a failed rule affects downstream use.

    ``ERROR`` failures are blocking: the data must not be used for modelling until fixed.
    ``WARNING`` failures are usable but need an explicit handling decision.
    ``INFO`` results are descriptive facts worth knowing.
    """

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


_SEVERITY_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}

Detail = int | float | str | None


def _md_cell(text: str) -> str:
    """Escape characters that would break a Markdown table cell."""
    return text.replace("|", r"\|").replace("\n", " ")


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Outcome of one rule. Contains counts and row references, never record values."""

    rule_id: str
    description: str
    severity: Severity
    passed: bool
    affected: int
    population: int
    unit: str = "rows"
    details: dict[str, Detail] = field(default_factory=dict)
    row_refs: tuple[str, ...] = ()

    @property
    def blocking(self) -> bool:
        return not self.passed and self.severity is Severity.ERROR

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "description": self.description,
            "severity": self.severity.value,
            "passed": self.passed,
            "blocking": self.blocking,
            "affected": self.affected,
            "population": self.population,
            "unit": self.unit,
            "details": dict(sorted(self.details.items())),
            "row_refs": list(self.row_refs),
        }


@dataclass(frozen=True, slots=True)
class QualityReport:
    """Ordered collection of rule results (errors first, then warnings, then info)."""

    dataset: str
    results: tuple[CheckResult, ...]

    def __post_init__(self) -> None:
        ordered = tuple(
            sorted(self.results, key=lambda r: (_SEVERITY_ORDER[r.severity], r.rule_id))
        )
        object.__setattr__(self, "results", ordered)

    @property
    def blocking(self) -> bool:
        """True when any ERROR rule failed."""
        return any(r.blocking for r in self.results)

    @property
    def failed(self) -> tuple[CheckResult, ...]:
        return tuple(r for r in self.results if not r.passed)

    def get(self, rule_id: str) -> CheckResult:
        for result in self.results:
            if result.rule_id == rule_id:
                return result
        raise KeyError(rule_id)

    def counts(self) -> dict[str, int]:
        failed = self.failed
        return {
            "rules": len(self.results),
            "passed": len(self.results) - len(failed),
            "failed_error": sum(r.severity is Severity.ERROR for r in failed),
            "failed_warning": sum(r.severity is Severity.WARNING for r in failed),
            "failed_info": sum(r.severity is Severity.INFO for r in failed),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "blocking": self.blocking,
            "counts": self.counts(),
            "results": [r.to_dict() for r in self.results],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)

    def to_markdown(self) -> str:
        counts = self.counts()
        status = "BLOCKING ERRORS" if self.blocking else "no blocking errors"
        lines = [
            f"# Data quality report - {self.dataset}",
            "",
            f"Status: **{status}** - {counts['passed']}/{counts['rules']} rules passed; "
            f"failed: {counts['failed_error']} error, {counts['failed_warning']} warning, "
            f"{counts['failed_info']} info.",
            "",
            "| Severity | Rule | Result | Affected / population | Details |",
            "|---|---|---|---|---|",
        ]
        for r in self.results:
            details = "; ".join(f"{k}={v}" for k, v in sorted(r.details.items())) or "-"
            outcome = "pass" if r.passed else "FAIL"
            lines.append(
                f"| {r.severity.value} | `{r.rule_id}`: {_md_cell(r.description)} | {outcome} | "
                f"{r.affected:,} / {r.population:,} {r.unit} | {_md_cell(details)} |"
            )
        return "\n".join(lines) + "\n"
