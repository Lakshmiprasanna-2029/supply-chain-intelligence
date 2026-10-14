"""Package exception hierarchy.

Every error raised deliberately by this package derives from :class:`SupplyChainError`,
so callers (CLI, API, dashboard) can distinguish expected domain failures from bugs.
"""

from __future__ import annotations


class SupplyChainError(Exception):
    """Base class for all expected errors raised by ``supply_chain``."""


class ConfigurationError(SupplyChainError):
    """Settings or configuration are missing or invalid."""


class DataError(SupplyChainError):
    """Base class for problems with input data."""


class DataFileError(DataError):
    """A data file is missing, unreadable or in an unsupported format."""


class DataContractError(DataError):
    """Data was readable but violates its documented contract (columns, types, keys)."""
