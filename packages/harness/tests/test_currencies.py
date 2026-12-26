"""Rupees and dollars are kept apart: in the types, in the ledger and in a practice account."""

from __future__ import annotations

import copy
import json
import operator
import pickle
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import pytest
from harness.domain import ChargeBreakdown, CurrencyMismatch, Money, Price
from harness.events.catalogue import LedgerPosted, OrderFilled
from harness.ledger import Entry, Fill, Ledger

# --- amounts --------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [Money, Price])
@pytest.mark.parametrize(
    "act", [operator.add, operator.sub, operator.lt, operator.le, operator.gt, operator.ge]
)
def test_two_currencies_are_never_added_subtracted_or_compared(
    kind: type[Money] | type[Price], act: Callable[[Any, Any], Any]
) -> None:
    rupees, dollars = kind("100"), kind("100", "USD")
    for left, right in ((rupees, dollars), (dollars, rupees)):
        with pytest.raises(CurrencyMismatch, match=r"in two currencies"):
            act(left, right)
    act(dollars, kind("99", "USD"))  # and of one currency they are


def test_sums_and_the_largest_of_two_currencies_are_errors() -> None:
    mixed = [Money("1"), Money("2", "USD")]
    for act in (sum, max, min, sorted):
        with pytest.raises(CurrencyMismatch):
            act(mixed)  # type: ignore[operator]  # one of four functions


def test_the_same_number_in_two_currencies_is_not_the_same_amount() -> None:
    assert Money("5", "USD") != Money("5")
    assert (Money("5", "USD") == Money("5")) is False
    assert Money("5", "USD") == Money("5.00", "USD") == Decimal(5)
    assert len({Money("5"), Money("5", "USD"), Money("5.00", "USD")}) == 2


def _sent[A](amount: A) -> A:
    """As it comes out in another process."""
    return cast(A, pickle.loads(pickle.dumps(amount)))  # noqa: S301  # our own bytes


def test_an_amount_keeps_its_currency() -> None:
    fee = Money("1.50", "USD")
    assert Money("1.50").currency == "INR"
    kept = [fee + 1, 1 + fee, fee - Decimal("0.5"), 2 - fee, -fee, sum([fee, fee], Decimal(0))]
    kept += [_sent(fee), copy.copy(fee), copy.deepcopy(fee), Money(fee)]
    assert [(type(m), m.currency) for m in kept if isinstance(m, Money)] == [(Money, "USD")] * 10
    price = _sent(Price("64.25", "USD"))
    assert (price, price.currency) == (Price("64.25", "USD"), "USD")


def test_a_currency_is_never_put_on_an_amount_that_has_another() -> None:
    with pytest.raises(CurrencyMismatch):
        Money(Money("1", "USD"), "INR")
    for wrong in ("", "usd", "US", "DOLLARS"):
        with pytest.raises(ValueError, match="three letters"):
            Money("1", wrong)


def test_charges_of_two_markets_cannot_be_added() -> None:
    indian = ChargeBreakdown(items={"stt": Money("10")})
    american = ChargeBreakdown(items={"sec_fee": Money("0.02", "USD")})
    assert (american.total, american.dp) == (Money("0.02", "USD"), Money("0", "USD"))
    assert (american + american).total == Money("0.04", "USD")
    with pytest.raises(CurrencyMismatch):
        indian + american
    with pytest.raises(ValueError, match="one currency"):
        ChargeBreakdown(items=indian.items | american.items)


# --- the ledger -----------------------------------------------------------------------------------

DAY = date(2026, 12, 21)
US = "NYSE:HARBYLUX"


def _entry(ledger: Ledger, postings: dict[str, str], currency: str, **more: Any) -> Entry:
    return Entry(
        sequence=ledger.next_sequence,
        at=datetime(2026, 12, 21, 10, tzinfo=UTC),
        session=DAY,
        postings={name: Decimal(amount) for name, amount in postings.items()},
        kind=more.pop("kind", "CORRECTION"),
        currency=currency,
        **more,
    )


def test_the_ledger_keeps_a_balance_for_each_currency() -> None:
    ledger = Ledger.start(Decimal("1000.00"), {"USD": Decimal("50.00")})
    ledger.post(_entry(ledger, {"cash": "-1.00", "charges": "1.00"}, "USD"))
    ledger.post(_entry(ledger, {"cash": "-7.00", "charges": "7.00"}, "INR"))
    for _ in range(2):  # the second time from its saved form, with the entries carried over
        balances, problems = ledger.replay()
        assert problems == []
        assert balances.of("INR") == {"cash": 993, "charges": 7, "capital": -1000}
        assert balances.of("USD") == {"cash": 49, "charges": 1, "capital": -50}
        ledger.fold(DAY + timedelta(days=1), keep=0)
        ledger = Ledger.from_state(json.loads(json.dumps(ledger.to_state())))
        assert ledger.entries == ()


def test_an_entry_never_mixes_currencies() -> None:
    ledger = Ledger.start(Decimal("1000.00"), {"USD": Decimal("50.00")})
    before = ledger.to_state()
    fill = Fill("o1", US, "BUY", 1, Decimal("5.00"), Decimal("0.01"), "o1:0", currency="USD")
    postings = {name: str(v) for name, v in fill.postings(0, Decimal(0)).items()}
    with pytest.raises(CurrencyMismatch):  # a fill in dollars, booked in rupees
        ledger.post(_entry(ledger, postings, "INR", kind="FILL", fill=fill))
    assert ledger.to_state() == before
    ledger.post(_entry(ledger, postings, "USD", kind="FILL", fill=fill))
    assert ledger.replay()[1] == []


def test_a_ledger_that_balances_only_across_currencies_is_wrong() -> None:
    """Ten rupees too many and ten dollars too few add up to nothing, and are two mistakes."""
    ledger = Ledger.start(Decimal("1000.00"), {"USD": Decimal("50.00")})
    ledger.opening.of("INR")["cash"] += 10
    ledger.opening.of("USD")["cash"] -= 10
    _, problems = ledger.replay()
    assert problems == [
        "The opening balances don't sum to zero.",
        "The opening balances in USD don't sum to zero.",
    ]


def test_a_rupee_ledger_is_saved_without_a_word_on_currencies() -> None:
    ledger = Ledger.start(Decimal("1000.00"))
    ledger.post(_entry(ledger, {"cash": "-7.00", "charges": "7.00"}, "INR"))
    assert "currenc" not in json.dumps(ledger.to_state())


# --- the events that other processes read ---------------------------------------------------------


def test_a_fill_that_arrives_in_dollars_has_amounts_in_dollars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")
    sent = {
        "order_id": "o1",
        "fill_id": "o1:0",
        "instrument_id": US,
        "side": "BUY",
        "quantity": 1,
        "price": "64.25",
        "charges": "0.01",
        "filled_quantity": 1,
    }
    got = OrderFilled.model_validate({**sent, "currency": "USD"})
    assert (got.price, got.charges) == (Price("64.25", "USD"), Money("0.01", "USD"))
    assert OrderFilled.model_validate_json(got.model_dump_json()) == got
    older = OrderFilled.model_validate(sent)  # from before the field was there
    assert (older.currency, older.price) == ("INR", Price("64.25"))
    with pytest.raises(ValueError, match="can't be called USD"):
        OrderFilled.model_validate({**sent, "currency": "USD", "price": Price("64.25")})


def test_a_ledger_entry_that_mixes_currencies_is_not_an_event() -> None:
    def posted(one: str, other: str) -> LedgerPosted:
        lines = [
            {"account": "cash", "currency": one, "amount": "-5.00"},
            {"account": "charges", "currency": other, "amount": "5.00"},
        ]
        return LedgerPosted.model_validate({"entry_id": UUID(int=1), "lines": lines})

    assert posted("USD", "USD").lines[0].amount == Money("-5.00", "USD")
    with pytest.raises(ValueError, match="in two currencies"):
        posted("USD", "INR")
