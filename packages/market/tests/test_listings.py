import csv
import gzip
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from harness_market import (
    UPSTOX_URLS,
    ListedShare,
    ListNames,
    app_symbols,
    download_list,
    read_list,
    write_names,
)
from harness_market.listings import merge
from harness_market.providers.exchange_files import FileFormatError
from harness_market.session import IST

DAY = date(2026, 12, 21)


# Every company here is made up, and every row is cut to the columns that matter and a few around.
def isin(number: int, kind: str = "01", start: str = "INE") -> str:
    return f"{start}{number:03d}A{kind}010"


def upstox(*rows: dict[str, Any]) -> bytes:
    return gzip.compress(json.dumps(list(rows)).encode())


def entry(
    ticker: str,
    number: int,
    *,
    segment: str = "NSE_EQ",
    series: str = "EQ",
    scrip: object = "11",
    **more: object,
) -> dict[str, Any]:
    return {
        "segment": segment,
        "exchange": segment.partition("_")[0],
        "isin": isin(number),
        "trading_symbol": ticker,
        "name": f"{ticker} LIMITED",
        "exchange_token": scrip,
        "instrument_type": series,
        "lot_size": 1,
        "tick_size": 5.0,
        **more,
    }


EQUITY_L = (
    "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER,"
    " FACE VALUE\n"
    f"ALPHA,Alpha Limited,EQ,01-JAN-2000,10,1,{isin(1)},10\n"
    f"BETA,Beta Limited,BE,01-JAN-2001,10,1,{isin(2)},10\n"
)
SME_L = (
    "SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,ISIN_NUMBER,FACE_VALUE\n"
    f"SMALL,Small Limited,SM,01-JAN-2024,10,{isin(3)},10\n"
    f"ALPHA,Alpha Limited,EQ,01-JAN-2000,10,{isin(1)},10\n"
)
BSE_HEADER = "FinInstrmId,TckrSymb,SctySrs,FinInstrmNm,ISIN,NewBrdLotQty,ElgbltyNrmlMkt,DelFlg"


def bse_file(*rows: str) -> bytes:
    return "\n".join([BSE_HEADER, *rows]).encode()


def scrip(
    ticker: str, code: int, number: int, *, series: str = "A", on: int = 1, gone: str = "N"
) -> str:
    return f"{code},{ticker},{series},{ticker} LIMITED,{isin(number)},1,{on},{gone}"


def test_upstox_keeps_shares_and_marks_sme() -> None:
    blob = upstox(
        entry("ALPHA", 1),
        entry("SMALL", 2, series="SM"),
        entry("GOLDETF", 3, isin=isin(3, start="INF")),
        entry("ALPHABOND", 4, series="N1", isin=isin(4, kind="07")),
        entry("ALPHA26DECFUT", 5, segment="NSE_FO"),
        entry("011NSETEST", 6, isin="DUMMY0000001"),
        entry("PARTPAID", 7, isin=isin(7, start="IN9")),
    )
    (found,) = read_list(blob, name="NSE.json.gz", file_date=DAY)
    assert (found.exchange, found.source, found.file_date) == ("NSE", "upstox", DAY)
    assert [s.ticker for s in found.shares] == ["ALPHA", "SMALL", "PARTPAID"]
    assert [s.board for s in found.shares] == ["main", "sme", "main"]
    assert found.shares[0] == ListedShare(
        "NSE", "ALPHA", None, isin(1), "ALPHA LIMITED", "EQ", "main"
    )
    assert found.rejected == []


def test_upstox_bse_takes_the_scrip_code_from_the_exchange_token() -> None:
    blob = json.dumps(
        [
            entry("ALPHA", 1, segment="BSE_EQ", series="A", scrip="500001"),
            entry("TINY", 2, segment="BSE_EQ", series="MT", scrip=543210),
        ]
    ).encode()  # plain JSON is read too
    (found,) = read_list(blob, name="BSE.json", file_date=DAY)
    assert found.exchange == "BSE"
    assert [(s.scrip_code, s.board) for s in found.shares] == [
        ("500001", "main"),
        ("543210", "sme"),
    ]


def test_rows_that_cannot_be_used_are_set_aside() -> None:
    blob = upstox(
        entry("GOOD", 1),
        entry("GOOD", 1, series="BE"),  # the same share twice is one share
        entry("BADISIN", 2, isin="INE123"),
        entry("ONE", 3),
        entry("TWO", 3),  # two shares, one ISIN: which is right can't be known
        entry("SAME", 4),
        entry("SAME", 5),
        entry("NOT OK", 6),
        entry("", 7),
    )
    (found,) = read_list(blob, name="NSE.json.gz", file_date=DAY)
    assert [s.ticker for s in found.shares] == ["GOOD"]
    assert sorted(r.symbol for r in found.rejected) == [
        "",
        "BADISIN",
        "NOT OK",
        "ONE",
        "SAME",
        "SAME",
        "TWO",
    ]


@pytest.mark.parametrize(
    ("blob", "words"),
    [
        (b"<html><body>Access denied</body></html>", "web page"),
        (gzip.compress(b"<!DOCTYPE html>"), "web page"),
        (b"\x1f\x8b broken", "damaged"),
        (b"[{", "damaged"),
        (upstox(entry("ALPHA26DECFUT", 1, segment="NSE_FO")), "no share"),
        (upstox(entry("GOLDETF", 1, isin=isin(1, start="INF"))), "no share"),
        (json.dumps([{"segment": "NSE_EQ", "isin": isin(1)}]).encode(), "trading_symbol"),
        (b"SYMBOL,NAME OF COMPANY,SERIES\nALPHA,Alpha,EQ\n", "not a list"),
        (b"SYMBOL,NAME OF COMPANY,ISIN NUMBER\n", "series"),
        (b"", "not a list"),
    ],
)
def test_bad_files_are_refused(blob: bytes, words: str) -> None:
    with pytest.raises(FileFormatError, match=words):
        read_list(blob, name="NSE.json.gz", file_date=DAY)


def test_nse_equity_lists_merge_into_one() -> None:
    main = read_list(EQUITY_L.encode(), name="EQUITY_L.csv", file_date=DAY)
    sme = read_list(SME_L.encode(), name="SME_EQUITY_L.csv", file_date=date(2026, 12, 20))
    (found,) = merge([*main, *sme])
    assert found.exchange == "NSE" and found.source == "nse_equity_list"
    assert found.file_date == date(2026, 12, 20)
    assert [(s.ticker, s.series, s.board) for s in found.shares] == [
        ("ALPHA", "EQ", "main"),
        ("BETA", "BE", "main"),
        ("SMALL", "SM", "sme"),
    ]
    assert found.shares[2].name == "Small Limited"


def test_merge_keeps_exchanges_apart() -> None:
    nse = read_list(EQUITY_L.encode(), name="EQUITY_L.csv", file_date=DAY)
    bse = read_list(bse_file(scrip("ALPHA", 500001, 1)), name="BSE_EQ_SCRIP.csv", file_date=DAY)
    assert [(x.exchange, len(x.shares)) for x in merge([*nse, *bse])] == [("NSE", 2), ("BSE", 1)]


def test_bse_scrip_file() -> None:
    blob = gzip.compress(
        bse_file(
            scrip("ALPHA", 500001, 1),
            scrip("TINY", 543210, 2, series="M"),
            scrip("GONE", 500003, 3, gone="Y"),
            scrip("MOVED", 500004, 4, series="B", on=0),
            scrip("MOVED", 500004, 4, series="T"),
        )
    )
    (found,) = read_list(blob, name="BSE_EQ_SCRIP_21122026.csv", file_date=DAY)
    assert (found.exchange, found.source) == ("BSE", "bse_scrip_file")
    assert [(s.ticker, s.scrip_code, s.series, s.board) for s in found.shares] == [
        ("ALPHA", "500001", "A", "main"),
        ("TINY", "543210", "M", "sme"),
        ("MOVED", "500004", "T", "main"),
    ]


def test_nses_security_file_is_not_taken_for_bses() -> None:
    with pytest.raises(FileFormatError, match="BSE"):
        read_list(
            bse_file(scrip("ALPHA", 1, 1)), name="NSE_CM_security_21122026.csv", file_date=DAY
        )


def share(ticker: str, code: str | None = None, exchange: str = "BSE") -> ListedShare:
    return ListedShare(exchange, ticker, code, isin(1), ticker, "A", "main")


def test_app_symbols() -> None:
    shares = [
        share("INFY", exchange="NSE"),
        share("INFY", "500209"),
        share("", "500001"),
        share("A.B", "500002"),
        share("TWIN", "500003"),
        share("TWIN", "500004"),
        share(""),
    ]
    assert [symbol for symbol, _ in app_symbols(shares)] == [
        "INFY",
        "BSE:INFY",
        "BSE:500001",
        "BSE:500002",
        "BSE:500003",
        "BSE:500004",
    ]


def test_download_reads_upstox(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        return upstox(entry("ALPHA", 1))

    found = download_list("NSE", fetch)
    assert asked == [UPSTOX_URLS["NSE"]]
    assert found.file_date == datetime.now(IST).date() and found.shares[0].ticker == "ALPHA"
    with pytest.raises(FileFormatError, match="no share of BSE"):
        download_list("BSE", fetch)
    monkeypatch.setattr("harness_market.listings.MAX_UNPACKED", 20)
    with pytest.raises(FileFormatError, match="too large"):
        download_list("NSE", fetch)
    monkeypatch.setattr("harness_market.listings.MAX_DOWNLOAD", 20)
    with pytest.raises(FileFormatError, match="too large"):
        download_list("NSE", fetch)


def test_the_default_download_stops_at_the_cap_and_passes_errors_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def stream(status: int, body: bytes) -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(status, content=body))
        client = httpx.Client(transport=transport)
        monkeypatch.setattr(httpx, "stream", lambda method, url, **_: client.stream(method, url))

    stream(200, upstox(entry("ALPHA", 1)))
    assert download_list("NSE").shares[0].ticker == "ALPHA"
    monkeypatch.setattr("harness_market.listings.MAX_DOWNLOAD", 20)
    with pytest.raises(FileFormatError, match="too large"):
        download_list("NSE")
    stream(403, b"no")
    with pytest.raises(httpx.HTTPStatusError):
        download_list("NSE")


def test_names_are_written_beside_the_prices_and_read_again(tmp_path: Path) -> None:
    names = ListNames(tmp_path / "market")
    assert names.details() == {}
    write_names(tmp_path / "market", [("NSE", "ALPHA", "Alpha, Limited", isin(1))])
    assert names.details() == {"ALPHA": ("Alpha, Limited", isin(1))}
    write_names(
        tmp_path / "market",
        [("NSE", "BETA", "Beta", isin(2)), ("BSE", "BSE:BETA", "Beta", isin(2))],
    )
    assert names.details() == {"BETA": ("Beta", isin(2))}
    assert list(ListNames(tmp_path / "market", "BSE").details()) == ["BSE:BETA"]
    assert [p.name for p in (tmp_path / "market").iterdir()] == ["names.csv"]
    with (tmp_path / "market" / "names.csv").open(newline="") as handle:
        assert next(csv.reader(handle)) == ["exchange", "symbol", "name", "isin"]
