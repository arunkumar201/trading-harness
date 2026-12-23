"""From signals to orders, in one direction: signals, target weights, then the orders to get there.

Backtest and paper trading share it. The orders still pass :mod:`harness.risk` when they are placed.
"""

from harness.construction.orders import diff
from harness.construction.targets import (
    Sizing,
    TargetPortfolio,
    VolatilityTarget,
    build_targets,
    equal_weight,
)

__all__ = [
    "Sizing",
    "TargetPortfolio",
    "VolatilityTarget",
    "build_targets",
    "diff",
    "equal_weight",
]
