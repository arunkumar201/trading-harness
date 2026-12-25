"""A backtest with the exchange's rules, as paper trading has them."""

from collections.abc import Sequence
from datetime import date
from typing import Any

import pytest
from harness.calendar import SessionCalendar
from harness.domain import ChargeableTrade, ChargeBreakdown, InstrumentId, Money
from harness.paper import PaperAccount
from harness.risk import InstrumentRule
from harness.strategy import BarView, PortfolioView, Signal
from harness.testing import FrameProvider, frame
from harness_backtest import build_report, rerun, run_backtest, run_card

LOCKED = [100.0, 105.0, 105.0, 105.0]


class Weekdays:
    """A calendar that knows no hours, so the account uses the normal ones."""

    def session(self, day: date, /) -> None:
        return None

    def add_sessions(self, day: date, count: int, /) -> date:
        return SessionCalendar(assume_weekdays=True).next_session(day)

    def covers(self, day: date, /) -> bool:
        return True


class OneRupee:
    def charges(self, trade: ChargeableTrade, /) -> ChargeBreakdown:
        return ChargeBreakdown(items={"stt": Money("1.00")})


class Rules:
    """A band of ``band`` percent, and one rupee for each trade."""

    def __init__(self, band: float = 5) -> None:
        self.calendar = Weekdays()
        self.charges = OneRupee()
        self._band = band

    def instrument(self, symbol: str) -> InstrumentId:
        return InstrumentId.of(symbol)

    def shut(self, day: date) -> str | None:
        return None

    def rule(self, symbol: str, day: date) -> InstrumentRule:
        return InstrumentRule(circuit_band_pct=self._band)


class BuyOnce:
    id = "once"

    def __init__(self) -> None:
        self._asked = False

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        first, self._asked = not self._asked, True
        return [Signal("A")] if first else None


def a_tenth(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: 0.1 for s in signals}


def play(rules: Any = None) -> Any:
    return run_backtest(FrameProvider(frame({"A": LOCKED})), BuyOnce(), sizing=a_tenth, rules=rules)


def test_with_the_rules_an_order_ends_with_its_session() -> None:
    result = play(Rules())
    assert (result.fills, result.blocked) == ([], {"UPPER_BAND": 1})
    assert [e.type for e in result.events if "Order" in e.type] == ["OrderAccepted", "OrderExpired"]
    report = build_report(result)
    assert report["orders_cancelled"] == {"It didn't fill in the session it was for.": 1}
    assert not any("price band" in warning for warning in report["warnings"])


def test_with_the_rules_a_fill_pays_their_charges() -> None:
    (fill,) = play(Rules(band=20)).fills
    assert fill.charges == 1


def test_the_rules_are_part_of_the_data_version() -> None:
    assert play(Rules()).versions == play(Rules()).versions
    assert len({play(r).versions.data for r in (None, Rules(), Rules(10))}) == 3


def test_a_run_card_asks_for_the_rules_the_run_had() -> None:
    card, source = run_card(play(Rules())), FrameProvider(frame({"A": LOCKED}))
    with pytest.raises(ValueError, match="exchange's rules"):
        rerun(card, source, strategy=BuyOnce(), sizing=a_tenth)
    again = rerun(card, source, strategy=BuyOnce(), sizing=a_tenth, rules=Rules())
    assert (again.same, again.changed) == (True, [])


def test_an_account_of_one_s_own_brings_its_own_rules() -> None:
    with pytest.raises(ValueError, match="account_factory"):
        run_backtest(
            FrameProvider(frame({"A": LOCKED})),
            BuyOnce(),
            account_factory=PaperAccount,
            rules=Rules(),
        )


def test_a_run_with_rules_needs_charge_rates_whatever_the_broker_takes() -> None:
    prices = FrameProvider(frame({"A": [100.0] * 5}, start="2023-03-30"))
    result = run_backtest(prices, BuyOnce(), sizing=a_tenth, rules=Rules(), costs="zero")
    assert result.equity.index[0].date() == date(2023, 4, 3)
    assert result.starts_late
