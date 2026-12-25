"""Company accounts as they were known on a given day. Every figure here is made up."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from harness.market import SyntheticProvider
from harness_market import InstrumentId
from harness_market.company_accounts import (
    Amount,
    BalanceSheet,
    CashFlow,
    Period,
    ProfitAndLoss,
    SampleAccounts,
    Unit,
    debt_to_equity,
    growth,
    net_margin,
    read_accounts,
)
from harness_market.session import IST

D = Decimal
ACME = InstrumentId("NSE:ACME")
ZELQORA = InstrumentId("NSE:ZELQORA")
PUBLISHED = datetime(2026, 5, 8, 17, 30, tzinfo=IST)
END = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 18, 0, tzinfo=IST)


class Source:
    name = "test"
    synthetic = True

    def __init__(self, *rows: Mapping[str, object]) -> None:
        self._rows = rows

    def rows(self, instrument: InstrumentId, /) -> tuple[Mapping[str, object], ...]:
        return self._rows


def row(statement: str = "profit_and_loss", **changes: Any) -> dict[str, Any]:
    return {
        "statement": statement,
        "instrument": "NSE:ACME",
        "period": "year",
        "period_end": "2026-03-31",
        "basis": "consolidated",
        "currency": "INR",
        "unit": 10_000_000,
        "available_at": PUBLISHED,
        **changes,
    }


def read(*rows: Mapping[str, object]) -> Any:
    return read_accounts(Source(*rows), ACME)


def last_year(**changes: Any) -> dict[str, Any]:
    published = PUBLISHED - timedelta(days=365)
    return row(**{"period_end": "2025-03-31", "available_at": published, **changes})


def test_a_hand_worked_company() -> None:
    """Sales went from 800 to 1,000 crore. Of the 1,000, 120 were left after tax."""
    accounts = read(
        last_year(revenue="800", net_profit="100"),
        row(
            revenue="1000.00",
            other_income="20.00",
            expenses="860.00",
            profit_before_tax="160.00",
            tax="40.00",
            net_profit="120.00",
        ),
        row(
            "balance_sheet",
            total_assets="900",
            total_liabilities="500",
            equity="400",
            debt="300",
            cash="50",
        ),
        row("cash_flow", operating="150", investing="-90", financing="-40", net_change="20"),
    )
    assert accounts.rejected == ()
    assert accounts.mismatches == []

    known = accounts.known(PUBLISHED)
    _, sheet, flow, profit = known
    assert isinstance(profit, ProfitAndLoss)
    assert isinstance(sheet, BalanceSheet)
    assert isinstance(flow, CashFlow)
    assert profit.amount("revenue") == Amount(D("10000000000"), "INR")
    assert flow.amount("investing") == Amount(D("-900000000"), "INR")
    assert growth(known, profit, "revenue") == D("0.25")
    assert growth(known, profit, "net_profit") == D("0.2")
    assert net_margin(profit) == D("0.12")
    assert debt_to_equity(sheet) == D("0.75")


def test_a_result_is_not_shown_before_it_was_published() -> None:
    accounts = read(row(revenue="1000"))
    assert accounts.known(PUBLISHED - timedelta(seconds=1)) == []
    assert len(accounts.known(PUBLISHED)) == 1
    with pytest.raises(ValueError, match="time zone"):
        accounts.known(datetime(2026, 5, 8))


def test_a_correction_counts_only_from_when_it_was_published() -> None:
    corrected = PUBLISHED + timedelta(days=30)
    # The source may list the correction first.
    accounts = read(
        row(revenue="900", available_at=corrected),
        row(revenue="1000"),
        last_year(revenue="800"),
    )
    before = accounts.known(corrected - timedelta(seconds=1))
    after = accounts.known(corrected)
    assert [s.revenue for s in before] == [D(800), D(1000)]
    assert [s.revenue for s in after] == [D(800), D(900)]
    assert growth(before, before[-1], "revenue") == D("0.25")
    assert growth(after, after[-1], "revenue") == D("0.125")


def test_a_correction_of_the_base_does_not_change_past_growth() -> None:
    accounts = read(
        last_year(revenue="800"),
        row(revenue="1000"),
        last_year(revenue="500", available_at=PUBLISHED + timedelta(days=1)),
    )
    then, later = accounts.known(PUBLISHED), accounts.known(PUBLISHED + timedelta(days=1))
    assert growth(then, then[-1], "revenue") == D("0.25")
    assert growth(later, later[-1], "revenue") == D(1)


@pytest.mark.parametrize("missing", [{}, {"debt": None}, {"debt": ""}, {"debt": " - "}])
def test_a_missing_figure_is_none_and_never_zero(missing: dict[str, Any]) -> None:
    (sheet,) = read(row("balance_sheet", equity="400", **missing)).known(PUBLISHED)
    assert sheet.debt is None
    assert sheet.amount("debt") is None
    assert debt_to_equity(sheet) is None


def test_zero_is_a_figure() -> None:
    (sheet,) = read(row("balance_sheet", equity="400", debt="0")).known(PUBLISHED)
    assert sheet.amount("debt") == Amount(D(0), "INR")
    assert debt_to_equity(sheet) == 0


@pytest.mark.parametrize("base", [None, "0", "-50"])
def test_no_growth_from_a_missing_or_negative_base(base: str | None) -> None:
    known = read(last_year(net_profit=base), row(net_profit="120")).known(PUBLISHED)
    assert growth(known, known[-1], "net_profit") is None


@pytest.mark.parametrize(
    "other",
    [
        {"basis": "standalone"},
        {"period": "quarter"},
        {"currency": "USD"},
        {"period_end": "2024-03-31"},
    ],
)
def test_no_growth_from_a_period_that_can_not_be_compared(other: dict[str, str]) -> None:
    known = read(last_year(revenue="800", **other), row(revenue="1000")).known(PUBLISHED)
    this_year = next(s for s in known if s.period_end == date(2026, 3, 31))
    assert growth(known, this_year, "revenue") is None


def test_growth_across_units_and_a_leap_year() -> None:
    known = read(
        row(
            period_end="2027-02-28",
            unit=Unit.LAKH,
            revenue="80000",
            available_at=NOW.replace(2027, 4),
        ),
        row(period_end="2028-02-29", revenue="1000", available_at=NOW.replace(2028, 4)),
    ).known(NOW.replace(2029))
    assert growth(known, known[-1], "revenue") == D("0.25")


@pytest.mark.parametrize("bottom", [None, "0", "-10"])
def test_no_ratio_over_a_missing_or_negative_figure(bottom: str | None) -> None:
    sheet, profit = read(
        row(revenue=bottom, net_profit="5"), row("balance_sheet", equity=bottom, debt="5")
    ).known(PUBLISHED)
    assert net_margin(profit) is None
    assert debt_to_equity(sheet) is None


def test_a_loss_is_a_negative_margin() -> None:
    (profit,) = read(row(revenue="300", net_profit="-100")).known(PUBLISHED)
    assert net_margin(profit) == D("-0.3333")


def test_totals_that_do_not_add_up_are_reported_and_kept() -> None:
    accounts = read(row("balance_sheet", total_assets="900", total_liabilities="500", equity="390"))
    (problem,) = accounts.mismatches
    assert "NSE:ACME consolidated balance_sheet, year to 2026-03-31" in problem
    assert "total_assets is 900, but its parts make 890." in problem
    assert len(accounts.known(PUBLISHED)) == 1


@pytest.mark.parametrize(
    ("assets", "wrong"),
    [("900.01", False), ("900.02", True), (None, False)],
)
def test_rounding_and_missing_figures_are_no_mismatch(assets: str | None, wrong: bool) -> None:
    sheet = row("balance_sheet", total_assets=assets, total_liabilities="500.00", equity="400.00")
    assert bool(read(sheet).mismatches) is wrong


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ({"revenue": 1000.0}, "never a float"),
        ({"revenue": "NaN"}, "revenue"),
        ({"revenue": "about 1000"}, "revenue"),
        ({"sales": "1000"}, "sales"),
        ({"currency": "rupees"}, "currency"),
        ({"unit": 12}, "unit"),
        ({"period": "month"}, "period"),
        ({"available_at": datetime(2026, 5, 8)}, "available_at"),
        ({"available_at": datetime(2026, 3, 31, 20, tzinfo=IST)}, "before the period was over"),
        ({"statement": "tax_return"}, "tax_return"),
        ({"instrument": "NSE:OTHER"}, "another company"),
    ],
)
def test_a_row_that_can_not_be_used_is_named_and_the_rest_go_on(
    bad: dict[str, Any], reason: str
) -> None:
    accounts = read(row(**bad), last_year(revenue="800"))
    assert len(accounts.statements) == 1
    (rejected,) = accounts.rejected
    assert rejected.startswith("Row 1: ")
    assert reason in rejected


def test_two_versions_from_the_same_moment_are_both_left_out() -> None:
    accounts = read(row(revenue="1000"), row(revenue="900"))
    assert accounts.statements == ()
    assert "2 different versions" in accounts.rejected[0]
    # The same row twice is one row.
    twice = read(row(revenue="1000"), row(revenue="1000"))
    assert len(twice.statements) == 1 and twice.rejected == ()


def test_consolidated_and_standalone_stay_apart() -> None:
    known = read(row(revenue="1000"), row(revenue="700", basis="standalone")).known(PUBLISHED)
    assert [(s.basis, s.revenue) for s in known] == [("consolidated", 1000), ("standalone", 700)]


def test_only_a_figure_has_an_amount() -> None:
    (profit,) = read(row(revenue="1000")).known(PUBLISHED)
    for name in ("debt", "source", "statement"):
        with pytest.raises(ValueError, match="no figure"):
            profit.amount(name)


def test_every_company_of_the_app_has_accounts_marked_as_made_up() -> None:
    source = SampleAccounts(END)
    for stock in SyntheticProvider().instruments():
        accounts = read_accounts(source, InstrumentId.of(stock.symbol))
        assert accounts.rejected == ()
        assert {s.statement for s in accounts.known(NOW)} == {
            "profit_and_loss",
            "balance_sheet",
            "cash_flow",
        }
        assert {s.period for s in accounts.known(NOW)} == set(Period)
        for statement in accounts.statements:
            assert statement.synthetic
            assert "made up" in statement.source
        assert accounts.mismatches == [], stock.symbol


def test_the_sample_corrects_one_quarter_in_december_2025() -> None:
    accounts = read_accounts(SampleAccounts(END), ZELQORA)

    def revenue(at: datetime) -> Decimal | None:
        return next(
            s.revenue
            for s in accounts.known(at)
            if isinstance(s, ProfitAndLoss)
            and s.period is Period.QUARTER
            and s.period_end == date(2025, 9, 30)
        )

    before = revenue(datetime(2025, 12, 1, tzinfo=IST))
    after = revenue(NOW)
    assert before is not None and after is not None and before > after


def test_the_sample_has_a_missing_debt_and_a_loss() -> None:
    nimbrask = read_accounts(SampleAccounts(END), InstrumentId("NSE:NIMBRASK")).known(NOW)
    assert all(s.debt is None for s in nimbrask if isinstance(s, BalanceSheet))
    known = read_accounts(SampleAccounts(END), InstrumentId("NSE:QUOVANTA")).known(NOW)
    (after_loss,) = (
        s
        for s in known
        if isinstance(s, ProfitAndLoss)
        and s.period is Period.YEAR
        and s.period_end == date(2026, 3, 31)
    )
    assert growth(known, after_loss, "net_profit") is None
    assert growth(known, after_loss, "revenue") is not None


def test_sample_years_and_cash_hold_together() -> None:
    known = read_accounts(SampleAccounts(END), ZELQORA).known(NOW)
    year = date(2026, 3, 31)
    quarters = [
        s
        for s in known
        if isinstance(s, ProfitAndLoss)
        and s.period is Period.QUARTER
        and year - timedelta(days=360) < s.period_end <= year
    ]
    whole = next(
        s
        for s in known
        if isinstance(s, ProfitAndLoss) and s.period is Period.YEAR and s.period_end == year
    )
    assert len(quarters) == 4
    assert whole.revenue == sum((s.revenue or 0) for s in quarters)
    sheets = [s for s in known if isinstance(s, BalanceSheet) and s.period is Period.YEAR]
    flows = [s for s in known if isinstance(s, CashFlow) and s.period is Period.YEAR]
    assert sheets[-1].cash - sheets[-2].cash == flows[-1].net_change  # type: ignore[operator]


def test_the_sample_does_not_change_as_days_go_by() -> None:
    earlier = read_accounts(SampleAccounts(date(2026, 6, 1)), ZELQORA).statements
    later = read_accounts(SampleAccounts(END), ZELQORA).statements
    assert earlier and set(earlier) < set(later)
    assert all(s.available_at.date() <= END for s in later)


def test_a_stock_outside_the_sample_has_no_accounts() -> None:
    accounts = read_accounts(SampleAccounts(END), InstrumentId("NSE:RELIANCE"))
    assert accounts.statements == accounts.rejected == ()
