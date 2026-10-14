"""Package exception hierarchy.

Every error raised deliberately by this package derives from :class:`SupplyChainError`,
so callers (CLI, API, dashboard) can distinguish expected domain failures from bugs.
"""

from __future__ import annotations


class SupplyChainError(Exception):
    """Base class for all expected errors raised by ``supply_chain``."""


class ConfigurationError(SupplyChainError):
    """Settings or configuration are missing or invalid."""
