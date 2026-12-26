"""How the clean days of a paper run are counted, and what makes the count start again."""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from harness.calendar import IST, SessionCalendar
from harness_api.money_code import MONEY_CODE, fingerprint
from harness_api.paper_run import Count, Record, count

CODE = {"harness.ledger": "a", "harness.risk": "b"}
# 23 and 24 December are a Wednesday and a Thursday, then Christmas and a weekend.
WED, THU, MON = date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 28)


def checked(day: date, differences: int = 0, **changed: str) -> Record:
    return Record(day, differences, CODE | changed)


def counted(*records: Record, at: str = "2026-12-28T23:00") -> Count:
    return count(records, datetime.fromisoformat(at).replace(tzinfo=IST), SessionCalendar())


def test_holidays_and_weekends_are_no_gap() -> None:
    assert counted(checked(WED), checked(THU), checked(MON)) == Count(clean=3, since=WED)


def test_a_day_without_a_check_starts_the_count_again() -> None:
    found = counted(checked(WED), checked(MON))
    assert (found.clean, found.since, found.restarted) == (1, MON, (THU, "no check was made"))


def test_today_is_no_gap_until_its_evening_is_over() -> None:
    same_day = counted(checked(WED), checked(THU), at="2026-12-28T17:00")
    assert (same_day.clean, same_day.restarted, same_day.waits) == (2, None, MON)
    next_day = counted(checked(WED), checked(THU), at="2026-12-29T09:00")
    assert (next_day.clean, next_day.restarted) == (0, (MON, "no check was made"))


def test_an_unexplained_difference_starts_the_count_again() -> None:
    found = counted(checked(WED), checked(THU, differences=2), checked(MON))
    assert (found.clean, found.restarted) == (1, (THU, "unexplained differences: 2"))


def test_an_explained_difference_does_not() -> None:
    explained = Record(THU, explained=True)
    days = (checked(WED), checked(THU, differences=2), explained, checked(MON))
    assert counted(*days).clean == 3
    # Nor does a clean second look undo the first one.
    again = counted(checked(THU, differences=2), checked(THU), at="2026-12-24T23:00")
    assert again.clean == 0


def test_the_fills_of_the_clean_days_are_counted() -> None:
    def filled(day: date, fills: int) -> Record:
        return Record(day, 0, CODE, fills=fills)

    # A second run of a day sees its fills again, so they count once.
    assert counted(filled(WED, 2), filled(THU, 3), filled(THU, 3), filled(MON, 0)).fills == 5
    assert counted(filled(WED, 2), filled(MON, 1)).fills == 1  # only since the gap


def test_changed_money_code_starts_the_count_again() -> None:
    days = (checked(WED), checked(THU, **{"harness.risk": "c"}))
    found = counted(*days, checked(MON, **{"harness.risk": "c"}))
    assert found.clean == 1 and found.restarted == (
        THU,
        "the code of orders, risk or the ledger changed: harness.risk",
    )


def test_the_fingerprint_follows_the_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert fingerprint().keys() == set(MONEY_CODE)  # every listed module is there
    # These decide when an order fills, or what the ledger books.
    assert {
        "harness.calendar",
        "harness.calendar_files",
        "harness_market.session",
        "harness_market.share_actions",
        "harness_api.intraday",
        # The same for US shares: their market, charges, rate and first dollars.
        "harness.abroad",
        "harness.markets",
        "harness.us_charges",
        "harness_api.us_shares",
        "harness_market.exchange_rates",
    } <= set(MONEY_CODE)
    package = tmp_path / "money_pkg"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "rule.py").write_text("LIMIT = 1\n")
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    first = fingerprint(["money_pkg"])
    assert fingerprint(["money_pkg"]) == first
    (package / "rule.py").write_text("LIMIT = 2\n")
    assert fingerprint(["money_pkg"]) != first
    with pytest.raises(RuntimeError, match="no module"):
        fingerprint(["harness.not_there"])
