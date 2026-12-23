"""Short names for what went into a run, so that two runs can be compared.

Each is a hash of the thing itself. The same name means the same content, also when a file was
changed without a commit or a price was corrected in place.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Any

import numpy as np
import pandas as pd
from harness.domain import IndexMembers
from harness.exchange import ExchangeRules
from harness.market import FIELDS, MarketDataProvider
from harness.paper import PaperAccount, RiskLimits

from harness_backtest.account import DatedPaperAccount
from harness_backtest.bands import PriceBands
from harness_backtest.charges import SCHEDULES


@dataclass(frozen=True, slots=True)
class Versions:
    data: str
    """Every price, listing and split that the run could read, before its first day too, with the
    price bands, the index members and the exchange's rules for each stock that it was given."""
    code: str
    """``harness`` and ``harness_backtest``. A strategy kept elsewhere is not in it."""
    limits: str
    charges: str


def digest(value: Any) -> str:
    text = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True).encode()
    return hashlib.sha256(text).hexdigest()[:16]


def data_version(source: MarketDataProvider, end: date) -> str:
    """The content of ``source`` up to ``end``. Later prices don't change it."""
    listed = sorted(source.instruments(), key=lambda i: (i.exchange, i.symbol))
    symbols = [i.symbol for i in listed]
    panel = source.panel(symbols, end=end)
    frames = [panel[name] for name in FIELDS] + [source.raw_closes(symbols, end=end)]
    first = panel["close"].index[0].date()
    parts = [
        digest([source.synthetic, [i.model_dump(mode="json") for i in listed]]),
        *(_frame(frame) for frame in frames),
        digest([a.model_dump(mode="json") for a in source.share_actions(symbols, first, end)]),
    ]
    return digest(parts)


def _frame(frame: pd.DataFrame) -> str:
    days = [str(day) for day in frame.index]
    values = frame.to_numpy(dtype="<f8")
    # A gap has one spelling here, whatever bits the source used for it.
    return digest(digest(days).encode() + np.where(np.isnan(values), np.nan, values).tobytes())


@lru_cache(maxsize=1)
def code_version() -> str:
    """The Python files of the packages that decide a result, as they were at the first call."""
    return digest([[p, *_sources(files(p))] for p in ("harness", "harness_backtest")])


def _sources(folder: Traversable) -> list[Any]:
    out: list[Any] = []
    for item in sorted(folder.iterdir(), key=lambda i: i.name):
        if item.is_dir():
            out += [[item.name, inside] for inside in _sources(item)]
        elif item.name.endswith(".py"):
            out.append([item.name, digest(item.read_bytes())])
    return out


def limits_version(limits: RiskLimits) -> str:
    # The number alone is not enough: every new set of limits starts at 1.
    return f"{limits.version}-{digest(limits.to_state())}"


def charges_version(account: PaperAccount) -> str:
    if isinstance(account, DatedPaperAccount):
        dated = f"NSE-{SCHEDULES['NSE'][-1].valid_from}-{digest(repr(SCHEDULES['NSE']))}"
        return dated if account.costs == "zerodha" else f"{dated}-{account.costs}"
    return account.costs


def _rules(source: MarketDataProvider, rules: ExchangeRules, days: Sequence[date]) -> list[Any]:
    """What the exchange had set for each session and stock."""
    symbols = sorted(i.symbol for i in source.instruments())
    out: list[Any] = []
    for day in days:
        known = [rules.rule(symbol, day) for symbol in symbols]
        out.append([rules.shut(day), [r and r.model_dump(mode="json") for r in known]])
    return out


def versions_of(
    source: MarketDataProvider,
    account: PaperAccount,
    days: Sequence[date],
    bands: PriceBands,
    members: Mapping[date, IndexMembers],
    rules: ExchangeRules | None = None,
) -> Versions:
    given: list[Any] = [
        bands.to_state(),
        [m.model_dump(mode="json") for m in members.values()],
    ]
    if rules is not None:
        given.append(_rules(source, rules, days))
    return Versions(
        data=digest([data_version(source, days[-1]), given]),
        code=code_version(),
        limits=limits_version(account.limits),
        charges=charges_version(account),
    )
