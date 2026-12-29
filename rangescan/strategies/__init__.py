"""Backtest strategies, in the order the app lists them.

To add a strategy, write a module that builds a base.Strategy and register it
here; the Strategy backtest tab picks it up with no other change.
"""

from __future__ import annotations

from . import trend, zone
from .base import Strategy

REGISTRY: dict[str, Strategy] = {}


def register(strategy: Strategy) -> None:
    REGISTRY[strategy.key] = strategy


register(trend.STRATEGY)
register(zone.STRATEGY)
