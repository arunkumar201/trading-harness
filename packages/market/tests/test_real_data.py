"""Names for the collected prices and the check of them, on small files in the exchange's layout.

Every company is made up, and nothing here opens a connection.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from harness.market import ShareAction
from harness_market import (
    BarStore,
    InstrumentId,
    InstrumentMaster,
    NamesFile,
    ShareActionFile,
    StoredHistory,
    TimeBar,
)
from harness_market.price_check import check_prices
from harness_market.real_data import main
from harness_market.session import IST

MON, TUE, WED, THU = (date(2026, 12, day) for day in (21, 22, 23, 24))
SECURITIES = (
    "FinInstrmId,TckrSymb,SctySrs,FinInstrmNm,ISIN,NewBrdLotQty,BidIntrvl,ElgbltyNrmlMkt,"
    "ElgbltyClsgAuctnSsn,DelFlg\n"
    "1,ALPHA,EQ,ALPHA LIMITED,INE001A01010,1,5,1,0,N\n"
    "2,BETA,EQ,BETA LIMITED,INE002A01010,1,5,1,0,N\n"
    "3,BROKEN,EQ,BROKEN LIMITED,INE003A01010,1,0,1,0,N\n"
)
BANDS = "Symbol,Series,Security Name,Band,Remarks\nALPHA,EQ,A,20,-\nBETA,EQ,B,20,-\nBROKEN,EQ,B,5,-"
INDUSTRIES = (
    "Company Name,Industry,Symbol,Series,ISIN Code\n"
    "Alpha Ltd.,Metals & Mining,ALPHA,EQ,INE001A01010\n"
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("This must not open a connection.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


def saved(folder: Path, name: str, text: str) -> str:
    file = folder / name
    file.write_text(text, encoding="utf-8")
    return str(file)


def collect(folder: Path, day: date, closes: dict[str, float]) -> None:
    """As the worker stores a session."""
    BarStore(folder, synthetic=False).write(
        TimeBar(
            instrument=InstrumentId(f"NSE:{symbol}"),
            interval="1d",
            start=datetime.combine(day, datetime.min.time(), IST).replace(hour=9, minute=15),
            open=Decimal(str(close)),
            high=Decimal(str(close)),
            low=Decimal(str(close)),
            close=Decimal(str(close)),
            volume=1000,
            source="nse",
        )
        for symbol, close in closes.items()
    )


def prices(folder: Path) -> StoredHistory:
    return StoredHistory(
        BarStore(folder, synthetic=False),
        actions=ShareActionFile(folder),
        instruments=NamesFile(folder),
    )


def split(folder: Path, symbol: str, day: date, ratio: float) -> None:
    action = ShareAction(symbol=symbol, ex_date=day, ratio=ratio)
    ShareActionFile(folder).add_actions([(action, "split")])


def test_names_and_sectors_show_for_listed_stocks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collect(tmp_path, MON, {"ALPHA": 100, "BETA": 50})
    provider = prices(tmp_path)
    assert {i.name for i in provider.instruments()} == {""}
    lists = [
        "--folder",
        str(tmp_path),
        "names",
        "--securities",
        saved(tmp_path, "NSE_CM_security_21122026.csv", SECURITIES),
        "--bands",
        saved(tmp_path, "sec_list.csv", BANDS),
        "--day",
        "2026-12-21",
    ]
    main(lists)
    assert "BROKEN" in capsys.readouterr().out
    main([*lists, "--sectors", saved(tmp_path, "sectors.csv", INDUSTRIES)])
    main(lists)  # again changes nothing
    found = {i.symbol: (i.name, i.sector, i.isin) for i in provider.instruments()}
    assert found == {
        "ALPHA": ("ALPHA LIMITED", "Metals & Mining", "INE001A01010"),
        "BETA": ("BETA LIMITED", "", "INE002A01010"),
    }
    # The same file serves INSTRUMENTS_FILE.
    master = InstrumentMaster.from_csv(NamesFile(tmp_path).path)
    assert master.resolve("NSE", "ALPHA", MON).lot_size == 1


def test_the_check_names_every_gap_jump_and_missing_name(tmp_path: Path) -> None:
    for day, closes in (
        (date(2026, 12, 17), {"ALPHA": 1000, "BETA": 50, "GONE": 9}),
        (date(2026, 12, 18), {"ALPHA": 1000}),
        (MON, {"ALPHA": 1000}),
        (WED, {"ALPHA": 200, "BETA": 51}),
    ):
        collect(tmp_path, day, closes)
    evening = datetime(2026, 12, 24, 20, 0, tzinfo=IST)
    found = check_prices(prices(tmp_path), now=evening)
    assert found.missing_days == [TUE, THU]
    assert [(g.symbol, g.first, g.last, g.sessions) for g in found.gaps] == [
        ("BETA", date(2026, 12, 18), MON, 2)
    ]
    assert [(j.symbol, j.day, j.since, round(j.move_pct)) for j in found.jumps] == [
        ("ALPHA", WED, MON, -80)
    ]
    assert found.unnamed == ["ALPHA", "BETA"]
    assert found.stopped == ["GONE"]
    assert found.problems == 6

    split(tmp_path, "ALPHA", WED, 5)  # a split shows no false fall
    assert check_prices(prices(tmp_path), now=evening).jumps == []


def test_todays_file_is_not_missed_before_the_evening(tmp_path: Path) -> None:
    collect(tmp_path, WED, {"ALPHA": 1})
    found = check_prices(prices(tmp_path), now=datetime(2026, 12, 24, 16, 0, tzinfo=IST))
    assert found.missing_days == []


def test_a_year_without_a_holiday_list_is_said_and_not_guessed(tmp_path: Path) -> None:
    collect(tmp_path, THU, {"ALPHA": 1})
    found = check_prices(prices(tmp_path), now=datetime(2028, 1, 5, 20, 0, tzinfo=IST))
    assert found.unchecked_years == [2028]
    assert date(2027, 1, 4) in found.missing_days
    assert not any(day.year == 2028 for day in found.missing_days)


def test_the_check_command_prints_what_it_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    check = ["--folder", str(tmp_path), "check"]
    with pytest.raises(SystemExit, match="No daily prices are stored"):
        main(check)
    collect(tmp_path, MON, {"ALPHA": 1000})
    collect(tmp_path, TUE, {"ALPHA": 200})
    assert main(check) == 1
    printed = capsys.readouterr().out
    assert "ALPHA on 2026-12-22: -80.0% since 2026-12-21" in printed
    assert "No name (1)" in printed
