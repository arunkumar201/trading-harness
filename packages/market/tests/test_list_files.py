import gzip
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from harness_market import InstrumentId, InstrumentMaster, bse_listing, nse_listing
from harness_market.providers.exchange_files import FileFormatError
from hypothesis import given, settings
from hypothesis import strategies as st

DAY = date(2026, 12, 21)
NEXT = date(2026, 12, 22)

# The layouts of the exchanges' files, cut to the columns that matter here and a few around
# them. Every company is made up. Tick size is in paise, as the exchanges write it.
HEADER = (
    "FinInstrmId,TckrSymb,SctySrs,FinInstrmNm,ISIN,NewBrdLotQty,ParVal,BidIntrvl,PricRg,"
    "ElgbltyNrmlMkt,ElgbltyClsgAuctnSsn,DelFlg"
)
BAND_HEADER = "Symbol,Series,Security Name,Band,Remarks"


def row(
    symbol: str,
    number: int = 1,
    *,
    code: int = 500001,
    series: str = "EQ",
    lot: int = 1,
    tick: str = "5",
    eligible: int = 1,
    auction: int = 0,
    deleted: str = "N",
) -> str:
    return (
        f"{code},{symbol},{series},{symbol} LIMITED,INE{number:03d}A01010,{lot},1000,{tick},"
        f"67.00-268.00,{eligible},{auction},{deleted}"
    )


def securities(*rows: str) -> bytes:
    return gzip.compress("\n".join([HEADER, *rows]).encode())


def bands(*rows: str) -> bytes:
    return "\n".join([BAND_HEADER, *rows]).encode()


ALPHA = row("ALPHA", 1, tick="10", auction=1)
BETA = row("BETA", 2, series="BE")
BANDS = bands("ALPHA,EQ,Alpha Ltd,No Band,-", "BETA,BE,Beta Ltd,5,-")


def test_nse_files_give_the_days_records() -> None:
    listing = nse_listing(securities(ALPHA, BETA), BANDS, DAY)
    master = listing.apply_to(InstrumentMaster([]))
    alpha = master.resolve("NSE", "ALPHA", DAY)
    assert (alpha.tick_size, alpha.lot_size, alpha.circuit_band_pct) == (Decimal("0.10"), 1, None)
    assert (alpha.isin, alpha.series, alpha.name) == ("INE001A01010", "EQ", "ALPHA LIMITED")
    assert alpha.closing_auction and alpha.valid_from == DAY
    beta = master.resolve("NSE", "BETA", DAY)
    assert (beta.tick_size, beta.circuit_band_pct) == (Decimal("0.05"), Decimal(5))
    assert not beta.closing_auction
    assert listing.rejected == []


def test_two_days_of_files_close_and_open_records() -> None:
    first = nse_listing(securities(ALPHA, BETA), BANDS, DAY).apply_to(InstrumentMaster([]))
    renamed = row("ALPHANEW", 1, tick="10", auction=1)
    new_bands = bands("ALPHANEW,EQ,Alpha Ltd,No Band,-", "GAMMA,EQ,Gamma Ltd,20,-")
    master = nse_listing(securities(renamed, row("GAMMA", 3)), new_bands, NEXT).apply_to(first)
    uid = master.resolve("NSE", "ALPHA", DAY).instrument_uid
    assert master.resolve("NSE", "ALPHANEW", NEXT).instrument_uid == uid
    assert master.resolve("NSE", "GAMMA", NEXT).circuit_band_pct == 20
    assert master.find(InstrumentId("NSE:BETA"), NEXT) is None
    assert master.resolve("NSE", "BETA", DAY).valid_to == DAY


def test_only_live_shares_are_read() -> None:
    listing = nse_listing(
        securities(
            ALPHA,
            row("ALPHA", 1, series="BL"),
            row("GONE", 4, deleted="Y"),
            row("011NSETEST", 5),
            row("BSEONLY$", 6),
            row("BOND", 7, series="GB"),
            # A stock that moved to trade-for-trade is listed twice, once switched off.
            row("BETA", 2, eligible=0),
            row("BETA", 2, series="BE"),
        ),
        BANDS,
        DAY,
    )
    assert [(v.symbol, v.series) for v in listing.rows] == [("ALPHA", "EQ"), ("BETA", "BE")]
    assert listing.rejected == []


def test_a_row_that_cannot_be_read_leaves_the_stock_as_it_was() -> None:
    first = nse_listing(securities(ALPHA, BETA), BANDS, DAY).apply_to(InstrumentMaster([]))
    broken = row("BETA", 2, series="BE", tick="0")
    listing = nse_listing(securities(ALPHA, broken), BANDS, NEXT)
    assert [r.symbol for r in listing.rejected] == ["BETA"]
    assert listing.apply_to(first).versions == first.versions


def test_an_isin_another_stock_left_gives_the_new_stock_its_own_id() -> None:
    sheet = bands("AAA,EQ,A,20,-", "BBB,EQ,B,20,-")
    master = InstrumentMaster([])
    days = [[row("AAA", 1)], [row("AAA", 2)], [row("AAA", 2), row("BBB", 1)]]
    for offset, rows in enumerate(days):
        listing = nse_listing(securities(*rows), sheet, DAY + timedelta(offset))
        master = listing.apply_to(master)
    last = DAY + timedelta(2)
    first, second = (master.resolve("NSE", s, last).instrument_uid for s in ("AAA", "BBB"))
    assert first != second


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ([row("BETA", 2, tick="-")], "tick"),
        ([row("BETA", 2, lot=0)], "lot"),
        ([row("BETA", 2).replace("INE002A01010", "BAD")], "ISIN"),
        ([row("NOBAND", 8)], "price band"),
        ([row("BETA", 2), row("BETA", 2, series="BE")], "listed twice"),
        ([row("BETA", 9), row("TWIN", 9)], "same ISIN"),
    ],
)
def test_bad_rows_are_set_aside_with_a_reason(rows: list[str], reason: str) -> None:
    sheet = bands("ALPHA,EQ,A,20,-", "BETA,EQ,B,20,-", "BETA,BE,B,20,-", "TWIN,EQ,T,20,-")
    listing = nse_listing(securities(ALPHA, *rows), sheet, DAY)
    assert [v.symbol for v in listing.rows] == ["ALPHA"]
    assert listing.rejected and all(reason in r.reason for r in listing.rejected)


def test_bse_uses_the_scrip_code_and_keeps_what_the_file_cannot_say() -> None:
    share = row("ALPHA", 1, code=500325, series="A")
    debt = row("ADEBT", 2, code=900001, series="F").replace("A01010", "A07019")
    listing = bse_listing(securities(share, debt), DAY)
    assert [v.symbol for v in listing.rows] == ["500325"]
    known = replace(listing.rows[0], sector="Energy", circuit_band_pct=Decimal(10))
    master = InstrumentMaster([known])
    later = bse_listing(securities(row("ALPHA", 1, code=500325, series="B")), NEXT)
    after = later.apply_to(master).resolve("BSE", "500325", NEXT)
    assert (after.series, after.sector, after.circuit_band_pct) == ("B", "Energy", Decimal(10))


@pytest.mark.parametrize(
    ("blob", "message"),
    [
        (securities(ALPHA)[:40], "damaged"),
        (b"<html>blocked</html>", "web page"),
        (HEADER.replace("BidIntrvl", "Tick").encode(), "BidIntrvl"),
        (f"{HEADER}\n{ALPHA}\n500002,BETA,EQ".encode(), "cut short"),
        (HEADER.encode(), "no stock"),
    ],
)
def test_a_file_that_is_not_the_list_is_refused(blob: bytes, message: str) -> None:
    with pytest.raises(FileFormatError, match=message):
        nse_listing(blob, BANDS, DAY)


STOCKS = st.dictionaries(
    st.sampled_from(range(1, 6)),
    st.tuples(st.sampled_from(["AAA", "BBB", "CCC", "DDD", "EEE"]), st.sampled_from(["1", "5"])),
    min_size=1,
    max_size=5,
).filter(lambda day: len({symbol for symbol, _ in day.values()}) == len(day))


@settings(max_examples=60, deadline=None)
@given(st.lists(STOCKS, min_size=1, max_size=6))
def test_at_most_one_record_per_stock_per_day(days: list[dict[int, tuple[str, str]]]) -> None:
    sheet = bands(*(f"{s},EQ,{s},20,-" for s in ["AAA", "BBB", "CCC", "DDD", "EEE"]))
    master = InstrumentMaster([])
    for offset, stocks in enumerate(days):
        rows = [row(symbol, isin, tick=tick) for isin, (symbol, tick) in stocks.items()]
        master = nse_listing(securities(*rows), sheet, DAY + timedelta(offset)).apply_to(master)
    for offset, stocks in enumerate(days):
        on = DAY + timedelta(offset)
        live = [v for v in master.versions if v.covers(on)]
        assert sorted(v.symbol for v in live) == sorted(symbol for symbol, _ in stocks.values())
        assert len({v.instrument_uid for v in live}) == len(live)
