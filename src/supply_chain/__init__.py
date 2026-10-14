"""Supply Chain Intelligence & Optimization.

Demand forecasting, inventory intelligence and constrained replenishment
optimization built on documented, provenance-aware data contracts.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("supply-chain-intelligence")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
