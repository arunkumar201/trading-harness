"""What the risk view says next to what the checks do."""

from __future__ import annotations

from decimal import Decimal

from harness.limit_use import LimitUse
from harness.paper import OrderTicket, PaperAccount, RiskLimits
from harness.risk import InstrumentRule
from harness.testing import FrameProvider, SessionClock, frame


def account(prices: dict[str, list[float]], **limits: object) -> PaperAccount:
    provider = FrameProvider(frame(prices), 1)
    return PaperAccount(provider, limits=RiskLimits(**limits), clock=SessionClock(provider))


def buy(symbol: str, quantity: int, price: float | None = None) -> OrderTicket:
    kind = "MARKET" if price is None else "LIMIT"
    return OrderTicket(symbol=symbol, side="BUY", quantity=quantity, order_type=kind, price=price)


def uses(acc: PaperAccount) -> dict[str, LimitUse]:
    return {use.name: use for use in acc.risk().limits}


def test_every_limit_is_shown() -> None:
    acc = account({"A": [100]}, instrument_rules={"b": InstrumentRule(tradable=False)})
    view = acc.risk()
    assert {use.name for use in view.limits} == set(RiskLimits.model_fields) - {
        "version",
        "instrument_rules",
    }
    assert view.exceptions == ["B"]
    assert (view.limits_version, view.trading_state, view.synthetic) == (
        acc.limits.version,
        "ACTIVE",
        acc.provider.synthetic,
    )
    for use in view.limits:
        assert use.limit == Decimal(str(getattr(acc.limits, use.name)))
        assert use.used in (None, 0)
        assert (use.used is None) == (use.used_pct is None)


def test_waiting_buys_count_as_the_checks_count_them() -> None:
    acc = account({"A": [100], "B": [100]})
    assert acc.place_order(buy("A", 1250, 100)).status == "OPEN"
    assert acc.place_order(buy("B", 500, 100)).status == "OPEN"
    now = uses(acc)
    assert (now["max_position_pct"].used, now["max_position_pct"].subject) == (Decimal("12.5"), "A")
    assert now["max_position_pct"].used_pct == 50
    assert (now["max_sector_pct"].used, now["max_sector_pct"].subject) == (Decimal("17.5"), "IT")
    assert now["max_gross_exposure_pct"].used == Decimal("17.5")
    assert (now["max_open_positions"].used, now["max_open_positions"].used_pct) == (2, 20)
    # Exactly the rest of the limit fits, and one share more doesn't.
    assert acc.place_order(buy("A", 1251, 100)).reason_code == "MAX_POSITION"
    assert acc.place_order(buy("A", 1250, 100)).status == "OPEN"
    assert uses(acc)["max_position_pct"].used_pct == 100


def test_a_loss_uses_up_the_daily_and_the_drawdown_limit() -> None:
    acc = account({"A": [100, 100, 90, 79]})
    acc.place_order(buy("A", 1900))
    acc.provider.advance()
    # Charges and slippage of the fill are a loss too.
    charged = uses(acc)["max_daily_loss"].used
    assert charged is not None and 0 < charged < 500
    acc.provider.advance()
    loss = uses(acc)["max_daily_loss"]
    assert (loss.used, loss.used_pct, loss.unit) == (Decimal(19_000), 63.3, "inr")
    assert acc.risk().trading_state == "ACTIVE"
    acc.set_limits(
        acc.limits.model_copy(update={"max_daily_loss": Decimal("19000.01")}),
        operator="arun",
        reason="test",
    )
    # A paisa short of the limit isn't the limit.
    assert uses(acc)["max_daily_loss"].used_pct == 99.9
    assert acc.risk().limits_version == 2
    acc.provider.advance()
    view = acc.risk()
    assert view.trading_state == "HALTED"
    assert view.trading_state_reason is not None
    drawdown = uses(acc)["max_drawdown_pct"]
    assert drawdown.used is not None and 4 < drawdown.used < 4.1


def test_the_strategy_nearest_to_its_pause_is_named() -> None:
    acc = account({"A": [100] * 4}, max_auto_fills_per_strategy=4)
    for strategy in ("s1", "s2", "s2"):
        acc.place_order(buy("A", 1), strategy_id=strategy)
    acc.provider.advance()
    fills = uses(acc)["max_auto_fills_per_strategy"]
    assert (fills.used, fills.used_pct, fills.subject) == (2, 50, "s2")
