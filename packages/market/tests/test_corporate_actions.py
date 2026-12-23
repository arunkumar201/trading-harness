import itertools
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pandas as pd
import pytest
from harness_market import InstrumentId, TimeBar
from harness_market.corporate_actions import (
    ActionType,
    CorporateAction,
    Holding,
    UnsupportedAction,
    adjust,
    apply_to_holding,
)
from harness_market.session import IST
from market_support import INFY, TCS
from oq_data.corporate_actions import CorporateAction as VendorAction
from oq_data.corporate_actions import adjust_prices

D = Decimal
FIRST = date(2026, 12, 7)  # a Monday
EX = date(2026, 12, 10)
AS_OF = datetime(2026, 12, 21, 18, 0, tzinfo=IST)
ANNOUNCED = datetime(2026, 11, 20, 17, 0, tzinfo=IST)


def action(kind: ActionType, ex: date = EX, **changes: Any) -> CorporateAction:
    values: dict[str, Any] = {
        "instrument": INFY,
        "type": kind,
        "ex_date": ex,
        "record_date": ex,
        "announced_at": ANNOUNCED,
        "available_at": ANNOUNCED + timedelta(minutes=5),
        "source": "test",
    }
    return CorporateAction(**(values | changes))


def split(new: int, old: int, ex: date = EX, **changes: Any) -> CorporateAction:
    return action(ActionType.SPLIT, ex, ratio=(new, old), **changes)


def bonus(extra: int, held: int, ex: date = EX, **changes: Any) -> CorporateAction:
    return action(ActionType.BONUS, ex, ratio=(extra, held), **changes)


def dividend(amount: str, ex: date = EX, **changes: Any) -> CorporateAction:
    return action(ActionType.CASH_DIVIDEND, ex, amount=D(amount), **changes)


def bar(day: date, close: str, volume: int = 1000, **changes: Any) -> TimeBar:
    value = D(close)
    made = TimeBar(
        instrument=INFY,
        interval="1d",
        start=datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST),
        open=value - 1,
        high=value + 2,
        low=value - 3,
        close=value,
        volume=volume,
        source="test",
    )
    return replace(made, **changes)


def without_zone() -> TimeBar:
    """A bar that got past its own check, so that the check in ``adjust`` is still tested."""
    made = bar(FIRST, "1000")
    object.__setattr__(made, "start", datetime(2026, 12, 7))
    return made


def series(*closes: str) -> list[TimeBar]:
    return [bar(FIRST + timedelta(days=i), close) for i, close in enumerate(closes)]


def closes(bars: tuple[TimeBar, ...]) -> list[Decimal]:
    return [b.close for b in bars]


# Four days before and on the ex-date: 7, 8, 9 December, then 10 December.


def test_a_five_for_one_split() -> None:
    raw = series("1000", "1010", "1005", "202")
    before = list(raw)
    result = adjust(raw, [split(5, 1)], AS_OF, False)
    assert closes(result.bars) == [D(200), D(202), D(201), D(202)]
    assert [b.volume for b in result.bars] == [5000, 5000, 5000, 1000]
    first = result.bars[0]
    assert (first.open, first.high, first.low) == (D("199.8"), D("200.4"), D("199.4"))
    assert result.actions == (split(5, 1),)
    assert raw == before  # the raw bars are untouched


def test_a_one_for_two_bonus() -> None:
    # 2 shares become 3, so 300 becomes 200 and 1000 shares become 1500.
    result = adjust(series("300", "300", "300", "200"), [bonus(1, 2)], AS_OF, False)
    assert closes(result.bars) == [D(200)] * 4
    assert [b.volume for b in result.bars] == [1500, 1500, 1500, 1000]


def test_a_cash_dividend() -> None:
    # The close before the ex-date is 200, so the factor is (200 - 10) / 200 = 0.95.
    raw = series("100", "180", "200", "190")
    result = adjust(raw, [dividend("10")], AS_OF, True)
    assert closes(result.bars) == [D(95), D(171), D(190), D(190)]
    assert [b.volume for b in result.bars] == [1000] * 4
    without = adjust(raw, [dividend("10")], AS_OF, False)
    assert without.bars == tuple(raw)
    assert without.actions == ()


def test_the_dividend_factor_uses_the_raw_close_when_a_split_follows() -> None:
    raw = series("100", "200", "190", "38")
    actions = [dividend("10", date(2026, 12, 9)), split(5, 1)]
    result = adjust(raw, actions, AS_OF, True)
    assert closes(result.bars) == [D(19), D(38), D(38), D(38)]


def test_prices_are_rounded_to_four_places() -> None:
    raw = series("100", "100", "100", "10")
    result = adjust(raw, [split(3, 1, date(2026, 12, 9)), split(3, 1)], AS_OF, False)
    assert [str(b.close) for b in result.bars[:3]] == ["11.1111", "11.1111", "33.3333"]


def test_an_action_after_the_last_bar_but_before_as_of_applies() -> None:
    result = adjust(series("1000"), [split(5, 1)], AS_OF, False)
    assert closes(result.bars) == [D(200)]


def test_an_action_known_after_as_of_has_no_effect() -> None:
    raw = series("1000", "1010", "1005", "202")
    late = split(5, 1, available_at=AS_OF + timedelta(seconds=1))
    merger = action(ActionType.MERGER, ratio=(1, 2), available_at=AS_OF + timedelta(days=1))
    result = adjust(raw, [late, merger], AS_OF, True)
    assert result.bars == tuple(raw)
    assert result.adjustment_version == adjust(raw, [], AS_OF, True).adjustment_version
    assert adjust(raw, [replace(late, available_at=AS_OF)], AS_OF, True).bars != tuple(raw)


def test_an_announced_action_waits_for_its_ex_date() -> None:
    raw = series("1000", "1010", "1005")
    known = [split(5, 1)]
    evening_before = datetime(2026, 12, 9, 23, 59, tzinfo=IST)
    assert adjust(raw, known, evening_before, False).bars == tuple(raw)
    # Midnight in India, though still 9 December in UTC.
    ex_day = datetime(2026, 12, 9, 18, 30, tzinfo=UTC)
    assert adjust(raw, known, ex_day, False).bars[0].close == D(200)


def test_an_action_with_no_earlier_bar_is_not_used() -> None:
    raw = [bar(EX, "200")]
    result = adjust(raw, [split(5, 1), dividend("5", date(2026, 12, 9))], AS_OF, True)
    assert result.bars == tuple(raw)
    assert result.actions == ()


def test_another_stocks_action_is_not_used() -> None:
    raw = series("1000", "1010")
    assert adjust(raw, [split(5, 1, instrument=TCS)], AS_OF, False).bars == tuple(raw)


def test_no_bars() -> None:
    assert adjust([], [split(5, 1)], AS_OF, True).bars == ()


@pytest.mark.parametrize("kind", [ActionType.RIGHTS, ActionType.MERGER, ActionType.SYMBOL_CHANGE])
def test_a_type_without_support_raises(kind: ActionType) -> None:
    terms: dict[str, Any] = {
        ActionType.RIGHTS: {"ratio": (1, 4), "amount": D(500)},
        ActionType.MERGER: {"ratio": (1, 2)},
        ActionType.SYMBOL_CHANGE: {},
    }[kind]
    event = action(kind, **terms)
    with pytest.raises(UnsupportedAction, match=kind.value):
        adjust(series("100", "100", "100", "100"), [event], AS_OF, False)
    with pytest.raises(UnsupportedAction, match=kind.value):
        apply_to_holding(Holding(INFY, 10, D(1000)), [event])


def test_a_split_and_a_bonus_on_one_day_in_either_order() -> None:
    raw = series("900", "900", "900", "90")
    both = [split(5, 1), bonus(1, 1)]
    one, two = (adjust(raw, order, AS_OF, False) for order in (both, both[::-1]))
    assert one == two
    assert closes(one.bars) == [D(90)] * 4
    # 3 shares: x5 is 15, half as many again is 22.5. Rounding between steps would depend on order.
    pair = [split(5, 1), bonus(1, 2)]
    held = Holding(INFY, 3, D(300))
    paid = [apply_to_holding(held, order, fraction_price=D(10)) for order in (pair, pair[::-1])]
    assert paid[0] == paid[1]
    assert (paid[0].holding.quantity, paid[0].cash) == (22, D(5))


def test_two_dividends_on_one_day_are_added() -> None:
    raw = series("200", "200", "200", "170")
    both = [dividend("10"), dividend("20")]
    one, two = (adjust(raw, order, AS_OF, True) for order in (both, both[::-1]))
    assert one == two
    assert closes(one.bars) == [D(170)] * 4


@pytest.mark.parametrize(
    "pair",
    [
        (split(5, 1), split(2, 1)),
        (split(5, 1), split(5, 1, source="other")),
        (bonus(1, 1), bonus(1, 2)),
        (dividend("10"), dividend("10", available_at=ANNOUNCED + timedelta(days=1))),
        (dividend("10"), dividend("11", source="other")),
        (split(5, 1), dividend("10")),
        (bonus(1, 1), dividend("10")),
    ],
)
def test_unclear_pairs_on_one_day_raise(pair: tuple[CorporateAction, CorporateAction]) -> None:
    for order in (pair, pair[::-1]):
        with pytest.raises(ValueError, match="2026-12-10"):
            adjust(series("100", "100", "100", "100"), order, AS_OF, True)
        with pytest.raises(ValueError, match="2026-12-10"):
            apply_to_holding(Holding(INFY, 10, D(1000)), order)


def test_a_split_and_a_dividend_on_one_day_are_fine_without_dividends() -> None:
    raw = series("100", "100", "100", "20")
    assert closes(adjust(raw, [split(5, 1), dividend("1")], AS_OF, False).bars) == [D(20)] * 4


def test_the_same_record_twice_counts_once() -> None:
    raw = series("1000", "1010")
    twice = adjust(raw, [split(5, 1), split(5, 1)], AS_OF, False)
    assert twice == adjust(raw, [split(5, 1)], AS_OF, False)


def test_a_dividend_as_large_as_the_price_raises() -> None:
    with pytest.raises(ValueError, match="previous close"):
        adjust(series("100", "100", "10", "5"), [dividend("10")], AS_OF, True)


def test_the_version_names_the_actions_used() -> None:
    raw = series("1000", "1010", "1005", "202")
    earlier = dividend("5", date(2026, 12, 9))

    def version(*actions: CorporateAction, dividends: bool = True) -> str:
        return adjust(raw, actions, AS_OF, dividends).adjustment_version

    used = version(split(5, 1), earlier)
    assert used == version(earlier, split(5, 1))
    assert used == version(split(5, 1), replace(earlier, amount=D("5.00")))
    in_utc = split(5, 1, announced_at=ANNOUNCED.astimezone(UTC))
    assert used == version(in_utc, earlier)
    assert used != version(split(5, 1))
    assert used != version(split(4, 1), earlier)
    assert version(split(5, 1), earlier, dividends=False) == version(split(5, 1))
    # Pinned, so a change to the hash can't pass unseen: stored results carry it.
    assert version(split(5, 1)) == "90db599aad0690bf"


def test_a_split_and_its_inverse_give_the_start_series() -> None:
    raw = series("1000.05", "999.95", "7.35")
    for new, old in itertools.product(range(1, 12), repeat=2):
        if new == old:
            continue
        there, back = split(new, old), split(old, new, EX + timedelta(days=1))
        assert adjust(raw, [there, back], AS_OF, False).bars == tuple(raw)
    # One at a time works too when four places hold the price between the two.
    for new in (2, 4, 5, 10):
        middle = adjust(raw, [split(new, 1)], AS_OF, False).bars
        assert adjust(middle, [split(1, new)], AS_OF, False).bars == tuple(raw)


def test_intraday_bars_use_the_day_in_india() -> None:
    # 03:45 UTC is 09:15 in India.
    old = bar(EX, "500", interval="1m", start=datetime(2026, 12, 9, 9, 59, tzinfo=UTC))
    new = bar(EX, "100", interval="1m", start=datetime(2026, 12, 10, 3, 45, tzinfo=UTC))
    assert closes(adjust([old, new], [split(5, 1)], AS_OF, False).bars) == [D(100), D(100)]


@pytest.mark.parametrize(
    ("bars", "as_of", "message"),
    [
        ([bar(FIRST, "1000"), bar(EX, "1", instrument=TCS)], AS_OF, "one instrument"),
        ([bar(FIRST, "1000"), bar(EX, "1", interval="1m")], AS_OF, "one interval"),
        ([bar(FIRST, "1000"), bar(FIRST, "1001")], AS_OF, "same start"),
        ([bar(date(2026, 12, 22), "1000")], AS_OF, "after as_of"),
        ([without_zone()], AS_OF, "time zone"),
        ([bar(FIRST, "1000")], AS_OF.replace(tzinfo=None), "time zone"),
    ],
)
def test_bad_input_to_adjust(bars: list[TimeBar], as_of: datetime, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        adjust(bars, [], as_of, False)


def test_a_one_to_one_bonus_on_a_holding() -> None:
    result = apply_to_holding(Holding(INFY, 10, D("1000.00")), [bonus(1, 1)])
    assert result.holding == Holding(INFY, 20, D("1000.00"))
    assert result.holding.average_cost == D("50.00")
    assert result.cash == 0


def test_a_split_keeps_the_total_cost_when_the_average_does_not_divide() -> None:
    result = apply_to_holding(Holding(INFY, 10, D("1000.00")), [split(3, 1)])
    assert result.holding.quantity == 30
    assert result.holding.average_cost == D("33.3333")
    assert result.holding.total_cost == D("1000.00")


def test_a_fraction_of_a_share_is_paid_in_cash() -> None:
    # 5 shares with 1 for 2: 7.5 shares, so 7 stay and half a share is sold at 66.70.
    held = Holding(INFY, 5, D("500.00"))
    result = apply_to_holding(held, [bonus(1, 2)], fraction_price=D("66.70"))
    assert result.holding == Holding(INFY, 7, D("500.00"))
    assert (result.fraction, result.cash) == (D("0.5"), D("33.35"))
    with pytest.raises(ValueError, match="fraction_price"):
        apply_to_holding(held, [bonus(1, 2)])


def test_a_consolidation_can_leave_no_share() -> None:
    held = Holding(INFY, 5, D("50.00"))
    result = apply_to_holding(held, [split(1, 10)], fraction_price=D(90))
    assert result.holding == Holding(INFY, 0, D("50.00"))
    assert result.cash == D(45)
    with pytest.raises(ValueError, match="no shares"):
        _ = result.holding.average_cost


def test_a_dividend_pays_cash_and_leaves_the_holding() -> None:
    held = Holding(INFY, 10, D("1000.00"))
    result = apply_to_holding(held, [dividend("2.75"), dividend("1")])
    assert (result.holding, result.cash) == (held, D("37.50"))


def test_a_holding_takes_the_actions_of_one_day_and_one_stock() -> None:
    held = Holding(INFY, 10, D(1000))
    with pytest.raises(ValueError, match="one ex-date"):
        apply_to_holding(held, [split(5, 1), bonus(1, 1, date(2026, 12, 11))])
    with pytest.raises(ValueError, match="NSE:TCS"):
        apply_to_holding(held, [split(5, 1, instrument=TCS)])
    for bad in (D(0), D("NaN")):
        with pytest.raises(ValueError, match="fraction_price"):
            apply_to_holding(held, [split(5, 1)], fraction_price=bad)
    assert apply_to_holding(held, []).holding == held


@pytest.mark.parametrize(
    ("quantity", "cost"), [(-1, D(1)), (1.5, D(1)), (True, D(1)), (1, D(-1)), (1, D("NaN")), (1, 1)]
)
def test_bad_holdings(quantity: Any, cost: Any) -> None:
    with pytest.raises(ValueError):
        Holding(INFY, quantity, cost)


@pytest.mark.parametrize(
    "changes",
    [
        {"instrument": "NSE:INFY"},
        {"type": "split"},
        {"ex_date": datetime(2026, 12, 10, tzinfo=IST)},
        {"record_date": date(2026, 12, 9)},
        {"ratio": None},
        {"ratio": (5, 0)},
        {"ratio": (-5, 1)},
        {"ratio": (5.0, 1)},
        {"ratio": (True, 1)},
        {"ratio": (5, 1, 1)},
        {"ratio": [5, 1]},
        {"ratio": (2, 2)},
        {"amount": D(5)},
        {"announced_at": datetime(2026, 11, 20)},
        {"available_at": datetime(2026, 11, 20)},
        {"available_at": ANNOUNCED - timedelta(seconds=1)},
        {"source": " "},
    ],
)
def test_bad_splits(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        replace(split(5, 1), **changes)


@pytest.mark.parametrize("amount", [None, D(0), D(-1), D("NaN"), D("Infinity"), 5, 5.0])
def test_bad_dividends(amount: Any) -> None:
    with pytest.raises(ValueError, match="amount"):
        replace(dividend("5"), amount=amount)


def test_other_types_check_their_terms() -> None:
    assert action(ActionType.SYMBOL_CHANGE, record_date=None).record_date is None
    assert action(ActionType.MERGER, ratio=(1, 2), amount=D(10)).amount == D(10)
    with pytest.raises(ValueError, match="ratio"):
        action(ActionType.SYMBOL_CHANGE, ratio=(1, 1))
    with pytest.raises(ValueError, match="amount"):
        action(ActionType.RIGHTS, ratio=(1, 4))
    with pytest.raises(ValueError, match="ratio"):
        dividend("5", ratio=(1, 1))


# The copied OpenQuant code on the same input.


def vendor(bars: list[TimeBar], *actions: VendorAction) -> pd.DataFrame:
    fields = ("open", "high", "low", "close", "volume")
    rows = [
        {"symbol": "INFY", "date": pd.Timestamp(b.start.astimezone(IST).date())}
        | {f: float(getattr(b, f)) for f in fields}
        for b in bars
    ]
    return adjust_prices(pd.DataFrame(rows), pd.DataFrame([a.to_row() for a in actions]))


def assert_same(frame: pd.DataFrame, ours: tuple[TimeBar, ...]) -> None:
    for name in ("open", "high", "low", "close"):
        theirs = frame[name].tolist()
        assert theirs == pytest.approx([float(getattr(b, name)) for b in ours], abs=0.00005001)
    assert frame["volume"].tolist() == [b.volume for b in ours]


def test_same_as_the_copied_code_for_a_dividend_a_bonus_and_a_split() -> None:
    raw = series("3000.55", "3010.15", "2990.35", "1500.05", "298.65")
    div, bon, spl = date(2026, 12, 9), EX, date(2026, 12, 11)
    ours = adjust(raw, [dividend("22.5", div), bonus(1, 1, bon), split(5, 1, spl)], AS_OF, True)
    theirs = vendor(
        raw,
        VendorAction("INFY", div, "dividend", amount=22.5),
        VendorAction("INFY", bon, "bonus", ratio=2.0),  # the copied code wants the total multiple
        VendorAction("INFY", spl, "split", ratio=5.0),
    )
    assert_same(theirs, ours.bars)


def test_the_copied_code_multiplies_two_dividends_on_one_day() -> None:
    raw = series("200", "200", "200", "170")
    ours = adjust(raw, [dividend("10"), dividend("20")], AS_OF, True)
    theirs = vendor(
        raw,
        VendorAction("INFY", EX, "dividend", amount=10),
        VendorAction("INFY", EX, "dividend", amount=20),
    )
    assert ours.bars[0].close == D(170)  # 200 - 10 - 20
    assert theirs["close"].iloc[0] == pytest.approx(171)  # 200 x 0.95 x 0.90


def test_the_copied_code_skips_what_it_does_not_know() -> None:
    raw = series("200", "200", "200", "170")
    unknown = VendorAction("INFY", EX, "merger", ratio=2.0)  # type: ignore[arg-type]
    assert_same(vendor(raw, unknown), tuple(raw))
    # A dividend larger than the price makes every earlier price zero. Ours raises.
    assert vendor(raw, VendorAction("INFY", EX, "dividend", amount=500))["close"].iloc[0] == 0


def test_instrument_ids_are_per_exchange() -> None:
    bse = InstrumentId("BSE:500209")
    raw = [bar(FIRST, "1000", instrument=bse)]
    assert adjust(raw, [split(5, 1)], AS_OF, False).bars == tuple(raw)
