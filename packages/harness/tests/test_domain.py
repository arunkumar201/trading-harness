"""The shared core types: money, ids and times mean the same thing everywhere."""

from __future__ import annotations

import ast
import copy
import pickle
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from harness import domain
from harness.domain import (
    Bar,
    ChargeableTrade,
    ChargeBreakdown,
    InstrumentId,
    Money,
    Price,
    Quality,
    Quantity,
    Quote,
    as_utc,
)
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

IST = ZoneInfo("Asia/Kolkata")
NAIVE = datetime(2026, 12, 22, 10, 0)
AWARE = datetime(2026, 12, 22, 10, 0, tzinfo=IST)

paise = st.integers(min_value=-(10**14), max_value=10**14).map(lambda n: Decimal(n).scaleb(-2))
amounts = paise.map(Money)
breakdowns = st.builds(
    ChargeBreakdown,
    **{name: amounts for name in ChargeBreakdown.model_fields},
)


class Holder(BaseModel):
    money: Money
    price: Price
    quantity: Quantity
    instrument: InstrumentId


@pytest.mark.parametrize("kind", [Money, Price])
def test_a_float_raises_type_error(kind: type[Money] | type[Price]) -> None:
    with pytest.raises(TypeError):
        kind(1.5)  # type: ignore[arg-type]
    assert kind("1.5") == Decimal("1.5")


@pytest.mark.parametrize("bad", [1.5, True, None])
def test_a_quantity_refuses_what_is_not_a_whole_number(bad: Any) -> None:
    with pytest.raises(TypeError):
        Quantity(bad)


def test_values_out_of_range_are_refused() -> None:
    for value in ("NaN", "Infinity", "1.005", "1e400", "abc"):
        with pytest.raises(ValueError):
            Money(value)
    for value in ("0", "-1", "1.00001"):
        with pytest.raises(ValueError):
            Price(value)
    with pytest.raises(ValueError):
        Quantity(-1)
    with pytest.raises(ValueError):
        Quantity("1.5")
    assert Quantity("0") == 0


def test_money_stays_money_and_never_takes_a_float() -> None:
    total = sum([Money("0.10"), Money("0.20")], Money("0"))
    assert isinstance(total, Money) and str(total) == "0.30"
    assert isinstance(total - Money("0.30"), Money)
    assert isinstance(-total, Money)
    with pytest.raises(TypeError):
        total + 0.1  # type: ignore[operator]
    with pytest.raises(ValueError):
        total + Decimal("0.001")


def test_in_a_model_money_is_a_string_in_json() -> None:
    held = Holder(money="12.5", price="1.5", quantity=3, instrument="nse:reliance")
    assert held.model_dump(mode="json") == {
        "money": "12.50",
        "price": "1.5000",
        "quantity": 3,
        "instrument": "NSE:RELIANCE",
    }
    assert Holder.model_validate_json(held.model_dump_json()) == held
    for field in ("money", "price", "quantity"):
        with pytest.raises(ValidationError):
            Holder.model_validate({**held.model_dump(), field: 1.5})
    Holder.model_json_schema()


def test_values_survive_copy_and_pickle() -> None:
    for value in (Money("1.50"), Price("2"), Quantity(3), InstrumentId("NSE:TCS")):
        for again in (copy.deepcopy(value), pickle.loads(pickle.dumps(value))):  # noqa: S301 (our own bytes)
            assert again == value and type(again) is type(value)


@given(amounts)
def test_money_written_to_json_and_read_back_is_equal(value: Money) -> None:
    class Note(BaseModel):
        money: Money

    again = Note.model_validate_json(Note(money=value).model_dump_json()).money
    assert again == value and str(again) == str(value)


@given(st.lists(breakdowns, max_size=20))
def test_adding_charges_never_loses_a_paisa(parts: list[ChargeBreakdown]) -> None:
    together = sum(parts, ChargeBreakdown())
    paise_in = sum(int(getattr(p, f) * 100) for p in parts for f in ChargeBreakdown.model_fields)
    assert int(together.total * 100) == paise_in


def test_parse_gives_the_same_text_back() -> None:
    assert str(InstrumentId.parse("NSE:RELIANCE")) == "NSE:RELIANCE"
    with pytest.raises(ValueError):
        InstrumentId.parse("RELIANCE")


@given(
    st.datetimes(
        min_value=datetime(1990, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.timezones()
    )
)
def test_an_aware_time_is_stored_as_the_same_instant_in_utc(at: datetime) -> None:
    stored = as_utc(at)
    assert stored.tzinfo is UTC
    assert stored.timestamp() == at.timestamp()


def test_a_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError):
        as_utc(NAIVE)


def _quote(**changes: Any) -> Quote:
    fields: dict[str, Any] = {
        "instrument_id": "NSE:RELIANCE",
        "last": "1500.05",
        "exchange_ts": AWARE,
        "received_ts": AWARE + timedelta(seconds=1),
        "sequence": 1,
        "provider": "sample",
        "quality": Quality.SIMULATED,
    }
    return Quote(**{**fields, **changes})


def _bar(**changes: Any) -> Bar:
    fields: dict[str, Any] = {
        "instrument_id": "NSE:RELIANCE",
        "interval": "1m",
        "start": AWARE,
        "open": "10",
        "high": "11",
        "low": "9",
        "close": "10.50",
        "volume": 100,
        "provider": "sample",
    }
    return Bar(**{**fields, **changes})


def test_quote_and_bar_refuse_a_time_without_a_zone() -> None:
    for name in ("exchange_ts", "received_ts"):
        with pytest.raises(ValueError):
            _quote(**{name: NAIVE})
    with pytest.raises(ValueError):
        _bar(start=NAIVE)
    assert _quote().exchange_ts.tzinfo is UTC
    assert _bar().start == AWARE and _bar().start.tzinfo is UTC


def test_the_domain_imports_only_the_standard_library_and_pydantic() -> None:
    allowed = sys.stdlib_module_names | {"pydantic", "pydantic_core"}
    for path in Path(domain.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in allowed or name.startswith("harness.domain"), (
                    f"{path.name} imports {name}"
                )


def test_a_trade_needs_typed_values() -> None:
    trade = ChargeableTrade(
        day=date(2026, 12, 22),
        instrument_id="NSE:RELIANCE",
        side="BUY",
        quantity=2,
        price="1500",
    )
    assert isinstance(trade.price, Price) and isinstance(trade.quantity, Quantity)
    with pytest.raises(ValidationError):
        ChargeableTrade.model_validate({**trade.model_dump(), "price": 1500.0})
