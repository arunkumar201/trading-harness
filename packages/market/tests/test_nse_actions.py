"""NSE's list of corporate actions, in the shape its website had. No test asks the real site."""

import json
from datetime import date

import pytest
from harness_market.providers.nse_actions import read_actions


def row(subject: str, symbol: str = "ABC", ex: str = "21-Dec-2026", series: str = "EQ") -> object:
    return {"symbol": symbol, "series": series, "subject": subject, "exDate": ex}


def read(*rows: object):  # type: ignore[no-untyped-def]
    return read_actions(json.dumps(rows).encode())


@pytest.mark.parametrize(
    ("subject", "kind", "ratio"),
    [
        (
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share",
            "split",
            5,
        ),
        ("Face Value Split From Rs.10 To Re.1", "split", 10),
        ("Consolidation Of Shares From Re 1/- Per Share To Rs 10/- Per Share", "split", 0.1),
        ("Bonus 1:1", "bonus", 2),
        ("Bonus issue 3:2", "bonus", 2.5),
    ],
)
def test_the_terms_are_read(subject: str, kind: str, ratio: float) -> None:
    ((action, found),) = read(row(subject)).actions
    assert (action.symbol, action.ex_date, found) == ("ABC", date(2026, 12, 21), kind)
    assert action.ratio == pytest.approx(ratio)


def test_what_it_cannot_read_is_named_and_the_rest_left_alone() -> None:
    found = read(
        row("Interim Dividend - Rs 5 Per Share"),
        row("Bonus Debentures 1:1"),
        row("Bonus 1:1", series="GS"),
        row("Face Value Split"),
        row("Bonus 1:1/Face Value Split (Sub-Division) - From Rs 10 To Rs 2", symbol="TWO"),
        row("Bonus 1:1", symbol="LATE", ex="-"),
    )
    assert found.actions == []
    assert found.unread == [
        "ABC on 2026-12-21",
        "TWO on 2026-12-21",
        "LATE without an ex-date",
    ]


@pytest.mark.parametrize("blob", [b"<html>", b'{"error": 1}'])
def test_a_web_page_is_no_list(blob: bytes) -> None:
    with pytest.raises(ValueError, match="did not send a list"):
        read_actions(blob)
