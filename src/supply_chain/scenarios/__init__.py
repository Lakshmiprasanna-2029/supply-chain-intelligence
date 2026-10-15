"""Operational scenario layer (stock, lead times, costs, constraints).

The source data (UCI Online Retail II) contains no inventory or supplier data. Every
operational value therefore comes from a scenario, whose ``provenance`` states whether it
is ``synthetic`` (generated here under documented assumptions) or ``user_supplied``. The
code never fills a missing operational field with an invented value.
"""

from supply_chain.scenarios.models import (
    ItemOperations,
    OperationalScenario,
    Provenance,
    Supplier,
    load_scenario,
    parse_scenario,
)
from supply_chain.scenarios.synthetic import SyntheticAssumptions, generate_synthetic_scenario

__all__ = [
    "ItemOperations",
    "OperationalScenario",
    "Provenance",
    "Supplier",
    "SyntheticAssumptions",
    "generate_synthetic_scenario",
    "load_scenario",
    "parse_scenario",
]
