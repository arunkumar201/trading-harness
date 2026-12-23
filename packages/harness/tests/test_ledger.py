"""Fill ids: a fill is booked once, however often it is reported."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from harness.ledger import Entry, Fill, Ledger
from harness.orders import OrderState, OrderTicket, Side
from harness.paper import PaperAccount
from harness.testing import FrameProvider, SessionClock, frame
from hypothesis import given
from hypothesis import strategies as st

DAY = date(2026, 12, 21)
CAPITAL = Decimal("1000000.00")


def entry(ledger: Ledger, fill: Fill, session: date = DAY) -> Entry:
    """The entry for ``fill``, worked out from what the ledger holds now."""
    held, _ = ledger.replay()
    return Entry(
        sequence=ledger.next_sequence,
        at=datetime(session.year, session.month, session.day, 10, tzinfo=UTC),
        session=session,
        postings=fill.postings(
            held.shares.get(fill.symbol, 0), held.get(f"position:{fill.symbol}")
        ),
        kind="FILL",
        fill=fill,
    )


def fill(number: int, side: Side, quantity: int, price: str, charges: str) -> Fill:
    amounts = Decimal(price), Decimal(charges)
    return Fill(f"o{number}", "RELIANCE", side, quantity, *amounts, f"o{number}:0")


def test_a_worked_example_with_every_fill_sent_twice() -> None:
    ledger = Ledger.start(CAPITAL)
    for number, one in enumerate(
        [
            fill(1, "BUY", 100, "1500.00", "178.11"),
            fill(2, "BUY", 50, "1530.00", "90.00"),
            fill(3, "SELL", 60, "1600.00", "110.00"),
        ],
        start=1,
    ):
        booked = entry(ledger, one)
        assert ledger.post(booked) is True
        before = ledger.to_state()
        assert ledger.post(booked) is False  # the very same entry
        assert ledger.post(replace(booked, sequence=ledger.next_sequence)) is False
        assert ledger.to_state() == before
        assert len(ledger.entries) == number

    balances, problems = ledger.replay()
    assert problems == []
    assert balances.shares == {"RELIANCE": 90}
    assert balances.accounts == {
        "capital": Decimal("-1000000.00"),
        # 1,000,000 - 150,178.11 - 76,590.00 + 95,890.00
        "cash": Decimal("869121.89"),
        "charges": Decimal("378.11"),
        # 226,500.00 for 150 shares is 1,510.00 each, and 60 of them left.
        "position:RELIANCE": Decimal("135900.00"),
        "realised": Decimal("-5400.00"),
    }


def test_two_equal_fills_with_their_own_ids_are_both_booked() -> None:
    ledger = Ledger.start(CAPITAL)
    for number in (1, 2):
        assert ledger.post(entry(ledger, fill(number, "BUY", 10, "100.00", "1.00")))
    assert ledger.replay()[0].shares == {"RELIANCE": 20}


def test_one_id_with_two_stories_is_refused() -> None:
    ledger = Ledger.start(CAPITAL)
    ledger.post(entry(ledger, fill(1, "BUY", 10, "100.00", "1.00")))
    before = ledger.to_state()
    with pytest.raises(ValueError, match="other details"):
        ledger.post(entry(ledger, fill(1, "BUY", 11, "100.00", "1.00")))
    assert ledger.to_state() == before


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["BUY", "BUY", "SELL", "CORRECT"]),
            st.integers(1, 100),
            st.integers(1, 500_000),
            st.integers(0, 50),
        ),
        max_size=25,
    )
)
def test_repeats_change_nothing_whenever_they_come(steps: list[tuple[str, int, int, int]]) -> None:
    """Buys, sells and corrections over many days, with old and new fills reported again."""
    ledger, booked, shares = Ledger.start(CAPITAL), [], 0
    spent = charges = corrected = Decimal("0.00")
    for number, (kind, quantity, paise, again) in enumerate(steps):
        session = DAY + timedelta(days=number)
        price = Decimal(paise).scaleb(-2)
        if kind == "CORRECT":
            now = datetime(session.year, session.month, session.day, tzinfo=UTC)
            postings = {"cash": price, "charges": -price}
            ledger.post(Entry(ledger.next_sequence, now, session, postings, "CORRECTION"))
            corrected += price
        elif kind == "BUY" or shares:
            side: Side = "BUY" if kind == "BUY" else "SELL"
            quantity = quantity if side == "BUY" else min(quantity, shares)
            one = entry(ledger, fill(number, side, quantity, str(price), "1.23"), session)
            assert ledger.post(one)
            booked.append(one)
            signed = quantity if side == "BUY" else -quantity
            shares += signed
            spent += price * signed
            charges += Decimal("1.23")
        ledger.fold(session, keep=3)
        ledger = Ledger.from_state(json.loads(json.dumps(ledger.to_state())))
        before = ledger.to_state()
        if booked:
            repeat = booked[again % len(booked)]
            assert ledger.post(replace(repeat, sequence=ledger.next_sequence)) is False
        assert ledger.to_state() == before

    balances, problems = ledger.replay()
    assert problems == []
    assert balances.shares.get("RELIANCE", 0) == shares
    assert balances.get("cash") == CAPITAL - spent - charges + corrected
    assert balances.get("charges") == charges - corrected
    assert sum(balances.accounts.values()) == 0


# --- in a paper account -------------------------------------------------------------------------


def _filled_once(sessions: int = 4) -> PaperAccount:
    provider = FrameProvider(frame({"A": [100.0] * sessions}), 1)
    acc = PaperAccount(provider, clock=SessionClock(provider))
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=10))
    provider.advance()
    acc.refresh()
    return acc


def test_an_order_that_lost_its_fill_is_not_filled_again() -> None:
    acc = _filled_once()
    (order,) = acc._book.orders.values()
    order.state, order.filled_quantity, order.last_fill = OrderState.ACCEPTED, 0, None
    cash, entries = acc._book.cash, acc.ledger
    acc.provider.advance()  # type: ignore[attr-defined]
    after = acc.snapshot()
    assert (acc._book.cash, acc.ledger, after.positions[0].quantity) == (cash, entries, 10)
    assert after.trading_state == "HALTED"
    assert "already booked" in (after.trading_state_reason or "")


def test_a_state_saved_before_fills_had_ids_still_loads() -> None:
    acc = _filled_once()
    state: dict[str, Any] = json.loads(json.dumps(acc.to_state()))
    saved_fill = state["ledger"]["entries"][0]["fill"]
    assert saved_fill.pop("fill_id") == f"{saved_fill['order_id']}:0"
    del state["ledger"]["folded_fills"]
    again = PaperAccount.from_state(state, acc.provider, clock=acc._clock)
    assert again.trading_state == "ACTIVE"
    assert again.to_state() == acc.to_state()


def test_books_with_a_fill_in_them_twice_stay_stopped() -> None:
    acc = _filled_once()
    state: dict[str, Any] = json.loads(json.dumps(acc.to_state()))
    state["ledger"]["folded_fills"] = [state["ledger"]["entries"][0]["fill"]["fill_id"]]
    again = PaperAccount.from_state(state, acc.provider, clock=acc._clock)
    assert again.trading_state == "HALTED"
    assert any("again" in str(d) for d in again.reconcile())
