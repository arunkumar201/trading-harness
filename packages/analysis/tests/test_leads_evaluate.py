from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from harness.charges import SCHEDULES, NoRates, charges_for
from harness.domain import ChargeableTrade, InstrumentId, Price, Quantity
from harness.market import DataMeta, Panel, SyntheticProvider
from harness_analysis.leads import Lead, Picks
from harness_analysis.leads.__main__ import main
from harness_analysis.leads.evaluate import (
    DeliveryCharges,
    LookAhead,
    NotBought,
    evaluate,
    lead_return,
    report_text,
)
from harness_market.announcements import Announcement

NAN = float("nan")
DAYS = [d.date() for d in pd.bdate_range("2026-01-05", periods=8)]


def made(closes: dict[str, list[float]], opens: dict[str, list[float]] | None = None) -> Panel:
    """One row a weekday from ``DAYS[0]``. A stock opens at its close unless ``opens`` says."""
    index = pd.DatetimeIndex(DAYS[: len(next(iter(closes.values())))])
    close = pd.DataFrame(closes, index=index, dtype=float)
    open_ = pd.DataFrame({**closes, **(opens or {})}, index=index, dtype=float)
    top = pd.concat([open_, close]).groupby(level=0).max() * 1.01
    low = pd.concat([open_, close]).groupby(level=0).min() * 0.99
    volume = close.notna() * 1000.0
    return {"open": open_, "high": top, "low": low, "close": close, "volume": volume}


def meta(synthetic: bool = False) -> DataMeta:
    return DataMeta(source="Test prices", as_of=DAYS[-1], adjusted=True, synthetic=synthetic)


def picks(*symbols: str) -> Picks:
    return Picks(
        leads=tuple(
            Lead(
                instrument_id=f"NSE:{symbol}",
                rank=rank,
                rules=("test",),
                reasons=("a reason",),
                against=("a risk",),
                close=Decimal(100),
                invalid_below=Decimal(90),
            )
            for rank, symbol in enumerate(symbols, 1)
        )
    )


def always(*symbols: str):
    return lambda panel, day, announcements: picks(*symbols)


# --- one lead --------------------------------------------------------------------------------


def test_a_lead_is_bought_at_the_next_open_and_sold_at_the_close_after_charges() -> None:
    # Picked on day 0 at 90, bought on day 1 at 100, sold on day 2 at 110.
    panel = made({"A": [90, 105, 110, 500], "B": [50, 50, 50, 50]}, {"A": [90, 100, 105, 500]})
    result = lead_return(panel, "NSE:A", DAYS[0], 2)
    assert result is not None
    assert (result.bought, result.sold) == (DAYS[1], DAYS[2])
    assert result.before_charges == pytest.approx(0.10)
    # On Rs 1,00,000: 118.74 to buy, and 129.46 to sell for Rs 1,10,000.
    assert result.after_charges == pytest.approx(0.10 - 0.0024820)
    assert result.average == pytest.approx(0.05 - 0.0024, abs=1e-4)  # charged like the lead
    assert not result.stopped


def test_a_lead_whose_days_have_not_passed_has_no_return_yet() -> None:
    panel = made({"A": [100, 100, 100]})
    assert lead_return(panel, "NSE:A", DAYS[0], 3) is None
    assert lead_return(panel, "NSE:A", DAYS[0], 2) is not None


def test_a_stock_that_nobody_could_buy_is_told_apart() -> None:
    panel = made({"GONE": [100, NAN, 100], "LOCKED": [100, 105, 110], "OK": [100, 100, 104]})
    for name in ("high", "low"):
        panel[name].loc[pd.Timestamp(DAYS[1]), "LOCKED"] = 105.0  # one price all day, 5% up
    for symbol in ("GONE", "LOCKED"):
        with pytest.raises(NotBought, match=symbol):
            lead_return(panel, f"NSE:{symbol}", DAYS[0], 2)
    other = lead_return(panel, "NSE:OK", DAYS[0], 2)
    assert other is not None
    assert other.average == pytest.approx(0.04 - 0.0023, abs=3e-4)  # neither is in the average


def test_a_stock_that_stops_trading_keeps_its_last_price_and_is_not_dropped() -> None:
    panel = made({"A": [100, 100, 60, NAN, NAN], "B": [100, 100, 100, 100, 100]})
    result = lead_return(panel, "NSE:A", DAYS[0], 4)
    assert result is not None
    assert result.stopped
    assert result.before_charges == pytest.approx(-0.4)
    assert result.average == pytest.approx(-0.2 - 0.0022, abs=3e-4)


def test_a_day_or_a_stock_without_prices_is_refused() -> None:
    panel = made({"A": [100, 100, 100]})
    with pytest.raises(ValueError, match="2026-01-04"):
        lead_return(panel, "NSE:A", date(2026, 1, 4), 1)
    with pytest.raises(ValueError, match="NSE:B"):
        lead_return(panel, "NSE:B", DAYS[0], 1)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_the_charges_are_those_of_the_sourced_table(side) -> None:
    starts = [row.valid_from for row in SCHEDULES["NSE"]]
    for day in [*starts, *(d - timedelta(days=1) for d in starts[1:]), date(2026, 12, 18)]:
        trade = ChargeableTrade(
            day=day,
            instrument_id=InstrumentId("NSE:A"),
            side=side,
            quantity=Quantity(7),
            price=Price("1234.55"),
        )
        expected = charges_for(day, side, Decimal("8641.85"))
        assert DeliveryCharges().charges(trade).total == expected.total


# --- a rule over many days ---------------------------------------------------------------------


def test_the_report_counts_every_lead_once() -> None:
    # Bought at each open and sold at the same close, against a stock that never moves.
    opens = {"A": [100.0] * 7}
    panel = made({"A": [100, 110, 90, 80, 120, 100.1, 100], "FLAT": [100] * 7}, opens)
    report = evaluate(always("A"), panel, meta(), horizons=(1,))
    (result,) = report.results
    assert report.days == 7
    assert (result.leads, result.lead_days, result.open, result.not_bought) == (6, 6, 1, 0)
    moves = [0.10, -0.10, -0.20, 0.20, 0.001, 0.0]
    assert result.before_charges == pytest.approx(sum(moves) / 6)
    assert result.average == pytest.approx(sum(moves) / 12 - 0.0023, abs=3e-4)
    assert result.gained == pytest.approx(2 / 6)  # 0.1% is less than the charges
    assert result.beat_average == pytest.approx(3 / 6)  # charges fall on both
    assert result.difference == pytest.approx(result.after_charges - result.average)
    assert result.worst_run is not None
    # Two runs of two losing days. The deeper one is named.
    assert (result.worst_run.first, result.worst_run.last) == (DAYS[1], DAYS[2])
    assert result.worst_run.days == 2
    assert result.worst_run.difference == pytest.approx(-0.075, abs=3e-4)


def test_only_the_days_asked_for_are_tested() -> None:
    seen = []

    def rule(panel: Panel, day: date, announcements: Sequence[Announcement]) -> Picks:
        seen.append(day)
        return Picks()

    panel = made({"A": [100.0] * 8})
    report = evaluate(rule, panel, meta(), start=DAYS[2], end=DAYS[4])
    assert set(seen) == set(DAYS[2:5])
    assert (report.first, report.last, report.days, report.quiet_days) == (DAYS[2], DAYS[4], 3, 3)
    with pytest.raises(ValueError, match="no session"):
        evaluate(rule, panel, meta(), start=date(2027, 1, 1))


def test_no_day_without_charge_rates_is_tested_and_the_report_says_so() -> None:
    panel = made({"A": [100.0] * 8})
    # 1 April 2023 was a Saturday, so the fourth of these days is the first with rates.
    index = pd.bdate_range("2023-03-29", periods=8)
    early = {name: values.set_axis(index) for name, values in panel.items()}
    report = evaluate(always("A"), early, meta(), horizons=(1,))
    assert (report.first, report.days) == (date(2023, 4, 3), 5)
    assert "There are no charge rates before 2023-04-01, so no earlier day is tested." in (
        report_text(report)
    )
    with pytest.raises(NoRates, match="No NSE charge rates for 2023-03-30"):
        evaluate(always("A"), early, meta(), end=date(2023, 3, 30))
    with pytest.raises(NoRates):
        lead_return(early, "NSE:A", date(2023, 3, 29), 1)


def _tomorrows_best(panel: Panel, day: date, announcements: Sequence[Announcement]) -> Picks:
    ahead = panel["close"].pct_change().shift(-1).loc[pd.Timestamp(day)].dropna()
    return picks(str(ahead.idxmax())) if len(ahead) else Picks()


def _last_row(panel: Panel, day: date, announcements: Sequence[Announcement]) -> Picks:
    return picks(str(panel["close"].iloc[-1].idxmax()))


def _needs_tomorrow(panel: Panel, day: date, announcements: Sequence[Announcement]) -> Picks:
    close = panel["close"]
    at = close.index.get_loc(pd.Timestamp(day))
    close.iloc[at + 1]
    return picks("A")


@pytest.mark.parametrize("rule", [_tomorrows_best, _last_row, _needs_tomorrow])
def test_a_rule_that_looks_ahead_is_caught(rule) -> None:
    panel = made({"A": [99, 90, 110, 90, 110, 120], "B": [100, 110, 90, 110, 90, 80]})
    with pytest.raises(LookAhead, match=str(DAYS[0])):
        evaluate(rule, panel, meta(), horizons=(1,))


def test_a_rule_gets_no_announcement_from_a_later_day() -> None:
    news = [
        Announcement(date=day, symbol="A", category="Result", subject="Profit", attachment=None)
        for day in DAYS[:4]
    ]
    seen: dict[date, list[date]] = {}

    def rule(panel: Panel, day: date, announcements: Sequence[Announcement]) -> Picks:
        seen[day] = [a.date for a in announcements]
        return Picks()

    evaluate(rule, made({"A": [100.0] * 4}), meta(), news)
    assert seen[DAYS[1]] == [DAYS[1], DAYS[0]]
    assert len(seen[DAYS[3]]) == 4


def test_random_picks_show_no_edge_beyond_charges(provider: SyntheticProvider) -> None:
    symbols = [i.symbol for i in provider.instruments()]

    def rule(panel: Panel, day: date, announcements: Sequence[Announcement]) -> Picks:
        return picks(*random.Random(day.toordinal()).sample(symbols, 5))  # noqa: S311

    report = evaluate(rule, provider.panel(symbols), provider.meta())
    assert [r.horizon for r in report.results] == [5, 20]
    for result in report.results:
        assert result.leads > 3000
        assert result.error is not None
        # Leads of nearby days share their holding days, so the plain error is allowed to grow.
        assert abs(result.difference) < 4 * result.error
        assert 0.0022 < result.before_charges - result.after_charges < 0.0027


# --- the report --------------------------------------------------------------------------------


def test_the_report_names_its_data_and_what_it_leaves_open() -> None:
    panel = made({"A": [100, 101, 102, 103], "B": [100, 100, 100, 100]})
    report = evaluate(always("A"), panel, meta(), horizons=(1,))
    text = report_text(report)
    assert report.data_version in text
    assert "4 sessions" in text
    assert "left the exchange" in text
    assert "move together" in text
    assert "proves nothing" not in text
    sample = evaluate(always("A"), panel, meta(synthetic=True), horizons=(1,))
    assert "proves nothing" in report_text(sample)


def test_the_data_version_changes_with_a_price() -> None:
    panel = made({"A": [100, 101, 102, 103]})
    first = evaluate(always("A"), panel, meta(), horizons=(1,))
    assert evaluate(always("A"), panel, meta(), horizons=(1,)).data_version == first.data_version
    changed = made({"A": [100, 101, 102, 104]})
    other = evaluate(always("A"), changed, meta(), horizons=(1,))
    assert other.data_version != first.data_version


def test_a_rule_without_leads_still_gives_a_report() -> None:
    report = evaluate(always(), made({"A": [100.0] * 4}), meta(), horizons=(1,))
    assert report.results[0].difference is None
    assert "no finished leads" in report_text(report)


def test_the_command_tests_the_rules_on_sample_prices(capsys: pytest.CaptureFixture[str]) -> None:
    main(["--start", "2026-10-01", "--end", "2026-10-09"])
    printed = capsys.readouterr().out
    assert "proves nothing" in printed
    assert "2026-10-01" in printed
