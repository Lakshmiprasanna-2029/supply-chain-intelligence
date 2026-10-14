"""Canonical daily demand dataset built from validated transaction lines.

Only observed source data is used here. Operational inputs such as on-hand stock, lead
times or costs are *not* part of this dataset; they live in a separate, explicitly
synthetic scenario layer.
"""

from supply_chain.datasets.demand import (
    DEMAND_COLUMNS,
    DemandConfig,
    DemandDataset,
    DemandMetadata,
    build_demand_dataset,
    load_demand_dataset,
    save_demand_dataset,
)

__all__ = [
    "DEMAND_COLUMNS",
    "DemandConfig",
    "DemandDataset",
    "DemandMetadata",
    "build_demand_dataset",
    "load_demand_dataset",
    "save_demand_dataset",
]
