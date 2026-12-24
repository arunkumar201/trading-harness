from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from harness.domain import Instrument
from harness.market import FIELDS, Panel, SyntheticProvider
from harness_analysis.leads import shares
from harness_analysis.leads.rules import pick
from harness_market.announcements import Announcement

DAYS = pd.bdate_range(end="2026-12-18", periods=70)
DAY = DAYS[-1].date()
QUIET = 2_000_000  # at 100 rupees a share, 20 crore a day


def panel(*symbols: str) -> Panel:
    """Stocks that stand still at 100: high 101, low 99, the same volume every day."""
    values = {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": float(QUIET)}
    return {
        f: pd.DataFrame(values[f], index=DAYS, columns=pd.Index(symbols), dtype=float)
        for f in FIELDS
    }


def set_day(
    made: Panel, symbol: str, close: float, times: float = 3.0, *, back: int = 0, open_: float = 100
) -> None:
    row = DAYS[-1 - back]
    bar = (open_, max(open_, close) + 0.5, min(open_, close) - 0.5, close, QUIET * times)
    for field, value in zip(FIELDS, bar, strict=True):
        made[field].loc[row, symbol] = value


def news(symbol: str, day: date = DAY, subject: str = "Wins an order") -> Announcement:
    return Announcement(
        date=day,
        symbol=symbol,
        category="Press Release",
        subject=subject,
        attachment="https://nsearchives.nseindia.com/corporate/a.pdf",
    )


def symbols(made: Panel, *said: Announcement, **settings: float) -> list[str]:
    leads = pick(made, DAY, said, **settings).leads  # type: ignore[arg-type]  # both are numbers
    return [lead.instrument_id for lead in leads]


def test_a_breakout_with_unusual_volume_is_a_lead() -> None:
    made = panel("M&M", "QUIET")
    set_day(made, "M&M", 104)
    (lead,) = pick(made, DAY, []).leads
    assert (lead.instrument_id, lead.rank, lead.rules) == ("NSE:M&M", 1, ("breakout",))
    assert (lead.close, lead.invalid_below) == (Decimal("104.00"), Decimal("100.00"))
    assert "₹104.00" in lead.reasons[0]
    assert "₹101.00" in lead.reasons[0]
    assert "3.0 times" in lead.reasons[1]
    assert any("3.8%" in point for point in lead.against)  # from 104 down to 100
    assert lead.sources == ()


@pytest.mark.parametrize(
    ("close", "times"),
    [
        (104, 1.9),  # usual volume
        (101, 3.0),  # at the 20-day high, not over it
        (97, 3.0),
    ],
)
def test_half_a_breakout_is_none(close: float, times: float) -> None:
    made = panel("AAA")
    set_day(made, "AAA", close, times)
    assert pick(made, DAY).leads == ()


def test_the_high_is_that_of_the_20_sessions_before() -> None:
    made = panel("RECENT", "OLD")
    for symbol, back in (("RECENT", 20), ("OLD", 21)):
        set_day(made, symbol, 108, 1, back=back)
        set_day(made, symbol, 104)
    assert symbols(made) == ["NSE:OLD"]


def test_an_announcement_with_unusual_volume_is_a_lead() -> None:
    made = panel("AAA", "SILENT")
    for symbol in ("AAA", "SILENT"):
        set_day(made, symbol, 100.8)
    (lead,) = pick(made, DAY, [news("AAA"), news("AAA"), news("OTHER")]).leads
    assert (lead.instrument_id, lead.rules) == ("NSE:AAA", ("announcement",))
    assert lead.invalid_below == Decimal("100.00")  # the close before the news
    (source,) = lead.sources
    assert source.title == "Wins an order"
    assert source.url == "https://nsearchives.nseindia.com/corporate/a.pdf"
    # The text of an announcement is only ever quoted as a source.
    assert "order" not in " ".join((*lead.reasons, *lead.against))


@pytest.mark.parametrize(("close", "times"), [(100.8, 1.9), (100, 3.0), (97, 3.0)])
def test_an_announcement_needs_volume_and_a_higher_price(close: float, times: float) -> None:
    made = panel("AAA")
    set_day(made, "AAA", close, times)
    assert symbols(made, news("AAA")) == []


def test_only_announcements_since_the_session_before_count() -> None:
    """2026-12-18 is a Friday, so the session before is Thursday."""
    made = panel("AAA")
    set_day(made, "AAA", 100.8)
    for back, found in ((-1, False), (0, True), (1, True), (2, False)):
        said = news("AAA", DAY - timedelta(days=back))
        assert bool(symbols(made, said)) is found, back


def test_both_rules_give_one_lead() -> None:
    made = panel("AAA")
    set_day(made, "AAA", 104)
    (lead,) = pick(made, DAY, [news("AAA")]).leads
    assert lead.rules == ("breakout", "announcement")
    assert lead.invalid_below == Decimal("100.00")


def test_a_rule_can_be_asked_alone() -> None:
    made = panel("BOTH", "SAID")
    set_day(made, "BOTH", 104)
    set_day(made, "SAID", 100.8)
    said = [news("BOTH"), news("SAID")]
    (lead,) = pick(made, DAY, said, only=("breakout",)).leads
    assert (lead.instrument_id, lead.rules, lead.sources) == ("NSE:BOTH", ("breakout",), ())
    found = pick(made, DAY, said, only=("announcement",)).leads
    assert {lead.instrument_id for lead in found} == {"NSE:BOTH", "NSE:SAID"}
    assert {lead.rules for lead in found} == {("announcement",)}


def test_a_thin_stock_is_left_out() -> None:
    made = panel("THIN", "ENOUGH")
    made["volume"]["THIN"] = 990_000.0  # 9.9 crore a day
    made["volume"]["ENOUGH"] = 1_000_000.0  # 10 crore a day
    for symbol in ("THIN", "ENOUGH"):
        # One very busy day does not make a thin stock easy to trade.
        set_day(made, symbol, 104, 50)
    assert symbols(made, news("THIN")) == ["NSE:ENOUGH"]
    assert len(symbols(made, min_traded_value=50_000_000)) == 2


def test_unusual_volume_is_a_setting() -> None:
    made = panel("AAA")
    set_day(made, "AAA", 104, 3)
    assert symbols(made, unusual_volume=3.0) == ["NSE:AAA"]
    assert symbols(made, unusual_volume=3.1) == []


@pytest.mark.parametrize("shares", [2, 1.25, 1.2, 0.1])  # 1:1, 1:4 and 1:5 bonus, consolidation
@pytest.mark.parametrize("back", [0, 5, 40])
def test_an_unadjusted_split_is_left_out_and_named(shares: float, back: int) -> None:
    made = panel("SPLIT", "FINE")
    for symbol in ("SPLIT", "FINE"):
        set_day(made, symbol, 104)
    rows = DAYS[-1 - back :]
    for field in ("open", "high", "low", "close"):
        made[field].loc[rows, "SPLIT"] /= shares
    made["volume"].loc[rows, "SPLIT"] *= shares
    found = pick(made, DAY, [news("SPLIT", subject="Bonus issue")])
    assert [lead.instrument_id for lead in found.leads] == ["NSE:FINE"]
    (issue,) = found.issues
    assert "SPLIT" in issue
    assert str(rows[0].date()) in issue


def test_a_split_while_the_stock_did_not_trade_is_found() -> None:
    made = panel("SPLIT")
    for field in ("open", "high", "low", "close"):
        made[field].loc[DAYS[-30] :, "SPLIT"] /= 2
    for field in FIELDS:
        made[field].loc[DAYS[-34:-30], "SPLIT"] = np.nan
    set_day(made, "SPLIT", 54, open_=50)
    found = pick(made, DAY)
    assert found.leads == ()
    assert len(found.issues) == 1


def test_a_sharp_real_rise_can_still_be_a_lead() -> None:
    made = panel("AAA")
    set_day(made, "AAA", 119, open_=117)  # inside the widest daily price band
    assert symbols(made) == ["NSE:AAA"]


def test_a_stock_without_a_price_that_day_or_in_the_weeks_before_is_left_out() -> None:
    made = panel("ABSENT", "NEW")
    for symbol in ("ABSENT", "NEW"):
        set_day(made, symbol, 104)
    for field in FIELDS:
        made[field].loc[DAYS[-1], "ABSENT"] = np.nan
        made[field].loc[: DAYS[-11], "NEW"] = np.nan
    assert pick(made, DAY).leads == ()


def test_a_hole_in_the_older_history_does_no_harm() -> None:
    made = panel("AAA")
    set_day(made, "AAA", 104)
    made["volume"].loc[DAYS[-40], "AAA"] = np.nan
    assert symbols(made) == ["NSE:AAA"]


def test_old_prices_give_no_leads() -> None:
    made = panel("AAA")
    set_day(made, "AAA", 104)
    found = pick(made, DAY + timedelta(days=3))
    assert found.leads == ()
    assert "2026-12-21" in found.issues[0]


def test_too_little_history_gives_no_leads() -> None:
    made = {f: frame.iloc[-20:] for f, frame in panel("AAA").items()}
    found = pick(made, DAY)
    assert found.leads == ()
    assert found.issues


def test_the_score_ranks_and_the_list_stops_at_ten() -> None:
    names = [f"S{i:02}" for i in range(12)]
    made = panel(*names, "BEST")
    for name in names:
        set_day(made, name, 112)  # far above its averages
    steady = 80 + 0.25 * np.arange(len(DAYS))
    for field, off in (("open", 0.0), ("high", 0.2), ("low", -0.2), ("close", 0.0)):
        made[field]["BEST"] = steady + off
    made["volume"].loc[DAYS[-1], "BEST"] *= 3
    set_day(made, "S07", 112, 4)  # the same score, more volume
    leads = pick(made, DAY).leads
    assert [lead.rank for lead in leads] == list(range(1, 11))
    assert [lead.instrument_id for lead in leads[:3]] == ["NSE:BEST", "NSE:S07", "NSE:S00"]


@pytest.mark.parametrize("change", [lambda f: f * 3, lambda f: f * np.nan])
def test_nothing_after_the_day_changes_the_list(
    provider: SyntheticProvider, change: Callable[[pd.DataFrame], pd.DataFrame]
) -> None:
    names = [i.symbol for i in provider.instruments()]
    full = provider.panel(names)
    days = full["close"].index
    seen = 0
    for i in range(100, len(days) - 1, 40):
        day = days[i].date()
        said = [news(name, day) for name in names]
        cut = {f: frame.iloc[: i + 1] for f, frame in full.items()}
        later = {f: pd.concat([cut[f], change(full[f].iloc[i + 1 :])]) for f in full}
        expected = pick(cut, day, said, unusual_volume=1.3)
        tomorrow = [news(name, days[i + 1].date(), "Later") for name in names]
        assert pick(later, day, [*said, *tomorrow], unusual_volume=1.3) == expected
        seen += len(expected.leads)
    assert seen > 20


def test_the_same_input_in_any_order_gives_the_same_list(provider: SyntheticProvider) -> None:
    names = [i.symbol for i in provider.instruments()]
    day = provider.last_session()
    said = [news(name, day, subject) for name in names for subject in ("One", "Two")]
    before = provider.panel(names)
    first = pick(before, day, said, unusual_volume=1.2)
    assert first.leads
    assert all(lead.reasons and lead.against for lead in first.leads)
    assert pick(provider.panel(names[::-1]), day, said[::-1], unusual_volume=1.2) == first
    recent = provider.panel(names, start=day - timedelta(days=120))  # how much is loaded
    assert pick(recent, day, said, unusual_volume=1.2) == first


def test_fund_units_are_not_scanned() -> None:
    class Listed:
        def instruments(self) -> list[Instrument]:
            return [
                Instrument(symbol="ACME", name="", sector="", isin="INE000A01011"),
                Instrument(symbol="GOLDBEES", name="", sector="", isin="INF204KB17I5"),
            ]

        def every_symbol(self) -> list[str]:
            return ["ACME", "GOLDBEES", "GONE", "BSE:ACME"]

    assert shares(Listed()) == ["ACME"]  # type: ignore[arg-type]
    assert shares(Listed(), gone=True) == ["ACME", "GONE"]  # type: ignore[arg-type]
