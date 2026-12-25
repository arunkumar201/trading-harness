"""Exchange rates: which one counts at a moment, and amounts worked out by hand.

March 2026 starts on a Sunday, so the 6th is a Friday and the 7th a Saturday.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from harness_market.exchange_rates import (
    Amount,
    NoRate,
    Rate,
    RateHistory,
    convert,
    sample_rates,
    total,
)
from harness_market.session import IST
from hypothesis import given
from hypothesis import strategies as st


def moment(day: int, hour: int = 18) -> datetime:
    return datetime(2026, 3, day, hour, tzinfo=IST)


def rate(day: int, value: str, known: datetime | None = None, **changes: object) -> Rate:
    """Rupees for one dollar at 13:00, known an hour later."""
    made = Rate("USD", "INR", Decimal(value), "test", moment(day, 13), known or moment(day, 14))
    return replace(made, **changes)


def inr(value: str | Decimal) -> Amount:
    return Amount(Decimal(value), "INR")


def usd(value: str | Decimal) -> Amount:
    return Amount(Decimal(value), "USD")


THURSDAY = rate(5, "85.10")
FRIDAY = rate(6, "85.40")
RATES = RateHistory([FRIDAY, THURSDAY])


def test_a_weekend_uses_the_last_known_rate_and_says_from_when_it_is() -> None:
    found = RATES.rate_at("USD", "INR", moment(8))
    assert found.value == Decimal("85.40")
    assert found.as_of == datetime(2026, 3, 6, 7, 30, tzinfo=UTC)
    assert found.source == "test"


def test_a_rate_counts_from_the_minute_it_was_known() -> None:
    assert RATES.rate_at("USD", "INR", moment(6, 13)) == THURSDAY
    assert RATES.rate_at("USD", "INR", moment(6, 14)) == FRIDAY


def test_a_rate_older_than_allowed_is_no_rate() -> None:
    allowed = FRIDAY.as_of + timedelta(days=5)
    assert RATES.rate_at("USD", "INR", allowed) == FRIDAY
    with pytest.raises(NoRate, match=r"USD/INR.*6 March 2026, 13:00 IST.*older than 5 days"):
        RATES.rate_at("USD", "INR", allowed + timedelta(seconds=1))

    strict = RateHistory([FRIDAY], max_age=timedelta(days=1))
    with pytest.raises(NoRate, match="older than 1 day,"):
        strict.rate_at("USD", "INR", moment(8))


def test_a_past_day_uses_the_rate_known_on_that_day() -> None:
    corrected = replace(FRIDAY, value=Decimal("85.90"), known_at=moment(9, 10))
    history = RateHistory([corrected, FRIDAY, THURSDAY])
    assert history.rate_at("USD", "INR", moment(5)) == THURSDAY
    assert history.rate_at("USD", "INR", moment(7)) == FRIDAY
    assert history.rate_at("USD", "INR", moment(9)) == corrected


def test_a_late_correction_of_an_older_day_is_not_the_newest_rate() -> None:
    corrected = replace(THURSDAY, value=Decimal("85.20"), known_at=moment(7))
    history = RateHistory([THURSDAY, FRIDAY, corrected])
    assert history.rate_at("USD", "INR", moment(8)) == FRIDAY


def test_a_pair_that_nobody_gave_is_no_rate() -> None:
    with pytest.raises(NoRate, match="no USD/INR rate was known at 1 March 2026"):
        RATES.rate_at("USD", "INR", moment(1))
    with pytest.raises(NoRate, match="no EUR/INR rate was known"):
        RATES.rate_at("EUR", "INR", moment(8))


def test_a_moment_without_a_time_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        RATES.rate_at("USD", "INR", datetime(2026, 3, 8))


@pytest.mark.parametrize(
    "changes",
    [
        {"value": 85.4},
        {"value": Decimal(0)},
        {"value": Decimal("NaN")},
        {"base": "usd"},
        {"quote": "USD"},
        {"source": " "},
        {"as_of": datetime(2026, 3, 6, 13)},
        {"known_at": moment(6, 12)},
    ],
)
def test_a_rate_that_makes_no_sense_is_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        replace(FRIDAY, **changes)


def test_rates_that_contradict_each_other_are_refused() -> None:
    RateHistory([FRIDAY, FRIDAY])
    with pytest.raises(ValueError, match="became known together"):
        RateHistory([FRIDAY, replace(FRIDAY, value=Decimal("85.41"))])
    turned = replace(THURSDAY, base="INR", quote="USD", value=Decimal("0.0117"))
    with pytest.raises(ValueError, match="one direction"):
        RateHistory([FRIDAY, turned])


def test_a_conversion_keeps_the_original_beside_the_rate_and_its_time() -> None:
    done = convert(usd("12.34"), "INR", moment(8), RATES)
    assert done.original == usd("12.34")
    assert done.converted == inr("1053.84")  # 12.34 x 85.40 = 1053.836
    assert done.unrounded == inr("1053.836")
    assert done.rate == FRIDAY


def test_the_other_way_divides_by_the_same_rate() -> None:
    done = convert(inr("100.00"), "USD", moment(8), RATES)
    assert done.converted == usd("1.17")  # 100 / 85.40 = 1.1709...
    assert done.rate == FRIDAY


@pytest.mark.parametrize(("dollars", "rupees"), [("0.25", "21.35"), ("-0.25", "-21.35")])
def test_half_a_paisa_rounds_away_from_zero(dollars: str, rupees: str) -> None:
    rates = RateHistory([rate(6, "85.38")])  # 0.25 x 85.38 = 21.345
    assert convert(usd(dollars), "INR", moment(8), rates).converted == inr(rupees)


def test_the_same_currency_needs_no_rate() -> None:
    done = convert(inr("10.50"), "INR", moment(8), RateHistory([]))
    assert (done.converted, done.rate) == (inr("10.50"), None)


def test_no_amount_comes_from_an_old_or_missing_rate() -> None:
    with pytest.raises(NoRate, match="older than 5 days"):
        convert(usd("1"), "INR", moment(20), RATES)
    with pytest.raises(NoRate, match="no USD/EUR rate was known"):
        convert(usd("1"), "EUR", moment(8), RATES)
    with pytest.raises(NoRate, match="older than 5 days"):
        total([inr("5"), usd("1")], "INR", moment(20), RATES)


PAISE = st.integers(-(10**15), 10**15).map(lambda n: Decimal(n).scaleb(-2))
VALUES = st.integers(500_000, 2_000_000).map(lambda n: Decimal(n).scaleb(-4))


@given(amount=PAISE, value=VALUES)
def test_there_and_back_is_exact_when_the_middle_is_not_rounded(
    amount: Decimal, value: Decimal
) -> None:
    rates = RateHistory([rate(6, str(value))])
    for start, other in ((inr(amount), "USD"), (usd(amount), "INR")):
        there = convert(start, other, moment(8), rates)
        assert convert(there.unrounded, start.currency, moment(8), rates).converted == start


@given(amount=PAISE, value=VALUES)
def test_there_and_back_through_rounded_amounts_is_within_one_cents_worth(
    amount: Decimal, value: Decimal
) -> None:
    """One paisa can't hold: a cent is about 85 paise, so whole cents lose what lies between."""
    rates = RateHistory([rate(6, str(value))])
    cents = convert(inr(amount), "USD", moment(8), rates).converted
    back = convert(cents, "INR", moment(8), rates).converted
    assert abs(back.value - amount) <= Decimal("0.01") * value

    paise = convert(usd(amount), "INR", moment(8), rates).converted
    assert convert(paise, "USD", moment(8), rates).converted == usd(amount)


def test_there_and_back_through_whole_cents_by_hand() -> None:
    cents = convert(inr("100.00"), "USD", moment(8), RATES).converted
    assert cents == usd("1.17")
    assert convert(cents, "INR", moment(8), RATES).converted == inr("99.92")  # 99.918


def test_a_total_shows_its_parts_and_their_rates() -> None:
    both = total([inr("1000.00"), usd("12.34")], "INR", moment(8), RATES)
    assert both.amount == inr("2053.84")
    assert [part.original for part in both.parts] == [inr("1000.00"), usd("12.34")]
    assert [part.rate for part in both.parts] == [None, FRIDAY]


def test_a_total_is_rounded_once_and_not_part_by_part() -> None:
    small = total([inr("0.40")] * 3, "USD", moment(8), RATES)  # 3 x 0.00468... = 0.01405...
    assert [part.converted for part in small.parts] == [usd("0.00")] * 3
    assert small.amount == usd("0.01")


@pytest.mark.parametrize(("sign", "cents"), [(1, "0.03"), (-1, "-0.03")])
def test_a_total_of_exactly_half_a_cent_rounds_away_from_zero(sign: int, cents: str) -> None:
    """2.13 / 85.20 is 0.025. Dividing each part first gives 0.02499..., which rounds to 0.02."""
    rates = RateHistory([rate(6, "85.20")])
    parts = [inr(sign * Decimal(value)) for value in ("0.01", "0.87", "1.25")]
    assert total(parts, "USD", moment(8), rates).amount == usd(cents)


def test_an_empty_total_is_zero() -> None:
    assert total([], "INR", moment(8), RATES).amount == inr("0.00")


def test_amounts_that_make_no_sense_are_refused() -> None:
    with pytest.raises(ValueError, match="Decimal"):
        Amount(1.5, "INR")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Decimal"):
        inr("Infinity")
    with pytest.raises(ValueError, match="smallest unit of 'JPY'"):
        Amount(Decimal(1), "JPY")


def test_the_made_up_rates_are_marked_and_have_none_for_a_weekend() -> None:
    rates = sample_rates(date(2026, 3, 1), date(2026, 3, 31))
    assert len(rates) == 22
    assert all(r.synthetic and r.source == "sample" for r in rates)
    assert all(r.as_of.astimezone(IST).weekday() < 5 for r in rates)
    done = convert(usd("1"), "INR", moment(8), RateHistory(rates))
    assert done.rate is not None
    assert done.rate.synthetic
    assert done.rate.as_of.astimezone(IST).date() == date(2026, 3, 6)


def test_a_made_up_day_has_the_same_rate_in_every_run() -> None:
    friday = date(2026, 3, 6)
    assert sample_rates(friday, friday) == [sample_rates(date(2026, 1, 1), friday)[-1]]
