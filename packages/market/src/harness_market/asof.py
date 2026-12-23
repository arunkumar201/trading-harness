"""What was known at one moment: prices, instruments, corporate actions and index members.

Each fact counts from its ``available_at``. A corrected fact keeps both versions, so a query for a
past moment still gets the value people saw then.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime
from functools import cached_property

from harness.domain import Bar, IndexMembers, Instrument, Price, Quantity

from harness_market.corporate_actions import CorporateAction, known_actions
from harness_market.ids import InstrumentId
from harness_market.indices import IndexHistory
from harness_market.reference import InstrumentMaster, InstrumentVersion
from harness_market.session import IST
from harness_market.store import BarStore
from harness_market.types import TimeBar


class AsOfView:
    """A ``harness.ports`` ``HistorySource`` and ``InstrumentSource`` as of ``at``.

    ``instruments`` may hold several records of one stock and ``valid_from``: the newest available
    one counts. Prices are raw. For adjusted ones pass ``bars``, ``actions`` and ``at`` to
    ``corporate_actions.adjust``.
    """

    name = "as_of"
    adjusted = False

    def __init__(
        self,
        at: datetime,
        *,
        prices: BarStore,
        instruments: Iterable[InstrumentVersion] = (),
        actions: Iterable[CorporateAction] = (),
        indices: IndexHistory | None = None,
    ) -> None:
        if at.utcoffset() is None:
            raise ValueError("at needs a time zone.")
        if prices.adjusted:
            raise ValueError("Prices the source adjusted hold later splits. Pass a raw store.")
        self.at = at
        self.synthetic = prices.synthetic
        self.actions = known_actions(actions, at)
        self._prices = prices
        self._versions = instruments
        self._indices = indices or IndexHistory([])

    @cached_property
    def master(self) -> InstrumentMaster:
        """The instrument master as it stood: no later record, and no end that was still ahead."""
        today = self.at.astimezone(IST).date()
        newest: dict[tuple[str, str, date], InstrumentVersion] = {}
        for version in self._versions:
            if version.valid_from > today or version.known_from() > self.at:
                continue
            key = version.exchange, version.instrument_uid, version.valid_from
            old = newest.get(key)
            if old is not None and old.known_from() == version.known_from() and old != version:
                raise ValueError(f"Two records became available together: {old} and {version}")
            if old is None or old.known_from() < version.known_from():
                newest[key] = version
        return InstrumentMaster(
            replace(v, valid_to=None) if v.valid_to is not None and v.valid_to >= today else v
            for v in newest.values()
        )

    def instruments(self) -> list[Instrument]:
        """The stocks listed on the day of ``at``."""
        today = self.at.astimezone(IST).date()
        return [
            stock
            for exchange in sorted({v.exchange for v in self.master.versions})
            for stock in self.master.details(exchange, today).values()
        ]

    def bars(
        self,
        instruments: Collection[InstrumentId],
        start: date | None = None,
        end: date | None = None,
    ) -> list[TimeBar]:
        """Raw daily bars, see ``BarStore.read_as_of``."""
        return self._prices.read_as_of("1d", self.at, instruments, start, end)

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[Bar]:
        """The same bars as the shared core type."""
        return [
            Bar(
                instrument_id=bar.instrument,
                interval=bar.interval,
                start=bar.start,
                open=Price(bar.open),
                high=Price(bar.high),
                low=Price(bar.low),
                close=Price(bar.close),
                volume=Quantity(bar.volume),
                provider=bar.source,
            )
            for bar in self.bars(instruments, start, end)
        ]

    def index_members(self, index: str, on: date) -> IndexMembers:
        return self._indices.index_members(index, on, self.at)
