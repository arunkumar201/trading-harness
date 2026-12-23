"""What the Indian cash market allows when an order could fill: which shares, and at what price."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, Self

from pydantic import BaseModel, ConfigDict, Field

from harness.calendar import IST
from harness.domain import InstrumentId, Side
from harness.execution.rules.bands import band_block, band_limits
from harness.execution.rules.pricing import impact, market_price
from harness.execution.rules.reasons import BlockReason


@dataclass(frozen=True, slots=True)
class StockDay:
    """What the exchange has set for one stock on one day."""

    tick: Decimal
    band: Decimal | None
    """A fraction. None for a stock without a fixed band."""
    previous_close: Decimal | None = None
    """What the band is measured from. On the day a stock lists, that is its issue price."""
    halted: bool = False

    def __post_init__(self) -> None:
        if self.band is not None and self.previous_close is None:
            raise ValueError("a stock with a price band needs the price it is measured from")


@dataclass(frozen=True, slots=True)
class Ask:
    """An order that the trade at ``last`` would fill if there were no rules."""

    order_id: str
    instrument_id: InstrumentId
    side: Side
    at: datetime
    last: Decimal
    shares: int
    """Still open, and no more than the trade has left."""
    tick: Decimal
    slippage_bps: Decimal | None
    """The fixed part. None for a limit order, which fills at ``last``."""


@dataclass(frozen=True, slots=True)
class Answer:
    shares: int
    price: Decimal
    reason: BlockReason | None = None
    """Set when ``shares`` is less than was asked for."""


def listing_block(stock: StockDay | None) -> BlockReason | None:
    if stock is None:
        return BlockReason.NOT_LISTED
    return BlockReason.HALTED if stock.halted else None


def settled_left(settled: int, sold: int) -> int:
    """T+1: only shares held since before today can be sold, each of them once."""
    return max(settled - sold, 0)


def volume_left(volume: int, share: Decimal, taken: int) -> int:
    """Shares one order may still take from a bar, in whole shares."""
    return max(int(volume * share) - taken, 0)


class FillRules(Protocol):
    def traded(self, instrument_id: InstrumentId, at: datetime, quantity: int | None) -> None:
        """A trade happened. Called once for each, in order, before its ``answer`` calls."""
        ...

    def answer(self, ask: Ask) -> Answer:
        """How much of ``ask`` may fill. The caller books exactly that."""
        ...


class RuleSettings(BaseModel):
    """Which rules apply. A result should store these, because they change it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    listing: bool = True
    """No fill in a halted or unlisted stock."""
    bands: bool = True
    tick: bool = True
    """Round a market order to the stock's own tick of that day."""
    settlement: bool = True
    """T+1: shares bought today can't be sold today."""
    volume_share: Decimal | None = Field(default=Decimal("0.05"), gt=0, le=1)
    """The most of a bar's volume that one order takes, as a fraction."""
    bar_seconds: int = Field(default=60, gt=0, le=86_400)
    impact_bps: Decimal = Field(default=Decimal(100), ge=0, lt=10_000)
    """Extra slippage for an order as large as the whole bar, less in proportion for a smaller
    one. The default adds 5 basis points at a 5% share. It is a guess, not a measurement."""

    @classmethod
    def off(cls) -> Self:
        return cls(
            listing=False,
            bands=False,
            tick=False,
            settlement=False,
            volume_share=None,
            impact_bps=Decimal(0),
        )


@dataclass(slots=True)
class _Bar:
    number: int
    volume: int | None = 0
    """None once a trade came without its quantity."""
    taken: dict[str, int] = field(default_factory=dict)
    sold: int = 0
    """Shares sold from the newest trade, which ``settled`` can't know about yet."""


class IndianMarketRules:
    """``FillRules`` for delivery trades on NSE and BSE.

    ``stock`` gives a stock's facts on a day, or None if it wasn't listed then. ``settled`` gives
    the shares that may be sold now: those held, less those bought today. It must not leave out
    shares promised to waiting sells, since the order asking is one of them, and it must count
    every fill of the trades before this one. Both are called for each possible fill, so they must
    be quick and must not block.

    Only volume that has already traded counts, so a bar still being built never shows its future.
    A whole bar can be passed as one trade. A trade with no quantity fills nothing while
    ``volume_share`` is on.
    """

    def __init__(
        self,
        stock: Callable[[InstrumentId, date], StockDay | None],
        settled: Callable[[InstrumentId], int],
        settings: RuleSettings | None = None,
    ) -> None:
        self.settings = settings or RuleSettings()
        self._stock = stock
        self._settled = settled
        self._bars: dict[InstrumentId, _Bar] = {}

    def traded(self, instrument_id: InstrumentId, at: datetime, quantity: int | None) -> None:
        number = int(at.timestamp()) // self.settings.bar_seconds
        bar = self._bars.get(instrument_id)
        if bar is None or bar.number != number:
            bar = self._bars[instrument_id] = _Bar(number)
        bar.sold = 0
        bar.volume = None if quantity is None or bar.volume is None else bar.volume + quantity

    def answer(self, ask: Ask) -> Answer:
        use, bar = self.settings, self._bars[ask.instrument_id]
        stock = self._stock(ask.instrument_id, ask.at.astimezone(IST).date())
        limits = None
        if use.bands and stock and stock.band is not None and stock.previous_close is not None:
            limits = band_limits(stock.previous_close, stock.band, stock.tick)
        blocked = listing_block(stock) if use.listing else None
        if blocked is None and limits is not None:
            outside = not limits[0] <= ask.last <= limits[1]
            blocked = (
                BlockReason.OUTSIDE_BAND if outside else band_block(ask.side, ask.last, *limits)
            )
        if blocked is not None:
            return Answer(0, ask.last, blocked)

        shares, reason = ask.shares, None
        if use.settlement and ask.side == "SELL":
            free = settled_left(self._settled(ask.instrument_id), bar.sold)
            if free < shares:
                shares, reason = free, BlockReason.NOT_SETTLED
        taken = bar.taken.get(ask.order_id, 0)
        if use.volume_share is not None:
            if bar.volume is None:
                return Answer(0, ask.last, BlockReason.VOLUME_UNKNOWN)
            free = volume_left(bar.volume, use.volume_share, taken)
            if free < shares:
                shares, reason = free, BlockReason.VOLUME_LIMIT
        bar.taken[ask.order_id] = taken + shares
        if ask.side == "SELL":
            bar.sold += shares

        price = ask.last
        if ask.slippage_bps is not None:
            slippage = ask.slippage_bps + impact(use.impact_bps, taken + shares, bar.volume or 0)
            tick = stock.tick if use.tick and stock else ask.tick
            price = market_price(ask.last, ask.side, slippage, tick)
            if limits is not None:  # slippage can't take a trade past the day's limits
                price = min(max(price, limits[0]), limits[1])
        return Answer(shares, price, reason)


__all__ = [
    "Answer",
    "Ask",
    "FillRules",
    "IndianMarketRules",
    "RuleSettings",
    "StockDay",
    "listing_block",
    "settled_left",
    "volume_left",
]
