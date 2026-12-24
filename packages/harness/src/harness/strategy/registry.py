"""The strategies that may be asked for by name and version.

A backtest names a strategy; it never brings code. Give a strategy a new version when its rules
change, and keep the old one, so that an earlier run can still be done again.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from harness.research import BacktestSpec
from harness.strategy import Strategy
from harness.tools import ToolError


@dataclass(frozen=True, slots=True)
class StrategyEntry:
    name: str
    version: int
    make: Callable[[BacktestSpec], Strategy]
    """Returns a new strategy for each run, because a strategy may remember things."""


class StrategyRegistry:
    def __init__(self, entries: Iterable[StrategyEntry] = ()) -> None:
        self._entries: dict[str, dict[int, StrategyEntry]] = {}
        for entry in entries:
            self.register(entry)

    def register(self, entry: StrategyEntry) -> None:
        if entry.version < 1:
            raise ValueError("a version is 1 or more")
        versions = self._entries.setdefault(entry.name, {})
        if entry.version in versions:
            raise ValueError(f"{entry.name} version {entry.version} is already registered")
        versions[entry.version] = entry

    def get(self, name: str, version: int | None = None) -> StrategyEntry:
        """The newest version, or exactly the one that is asked for."""
        versions = self._entries.get(name)
        if not versions:
            raise ToolError(f"There is no strategy named {name}.")
        if version is None:
            return versions[max(versions)]
        if version not in versions:
            raise ToolError(
                f"There is no version {version} of {name}. The newest is {max(versions)}."
            )
        return versions[version]


__all__ = ["StrategyEntry", "StrategyRegistry"]
