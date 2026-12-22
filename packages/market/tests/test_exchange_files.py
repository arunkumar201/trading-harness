import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from harness_market import BarStore, InstrumentId, backfill
from harness_market.providers import BseDailySource, NseDailySource, SampleSource, VibeSource
from harness_market.providers.exchange_files import FileFormatError
from harness_market.session import IST
from harness_market.testing import check_history_source
from market_support import DAY, INFY
from test_history import FakeLoader

FIXTURES = Path(__file__).parents[3] / "vendor/openquant/oq-data/tests/fixtures"
HEADER = (
    "TradDt,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,"
    "TtlTradgVol"
)
GOOD = "2026-12-21,STK,500209,INE009A01021,INFY,EQ,1234.05,1240.10,1230.00,1238.55,1000"
NOW = datetime(2026, 12, 21, 18, 0, tzinfo=IST)


def udiff(*rows: str, header: str = HEADER) -> bytes:
    return "\n".join([header, *rows]).encode()


def nse(blob: bytes | None, **options: object) -> NseDailySource:
    def fetch(url: str) -> bytes:
        if blob is None:
            raise FileNotFoundError(url)
        return blob

    return NseDailySource(fetch, delay=0, clock=lambda: NOW, **options)  # type: ignore[arg-type]


def test_prices_keep_their_exact_value() -> None:
    report = nse(udiff(GOOD)).day(DAY)
    (bar,) = report.bars
    assert (bar.instrument, bar.open, bar.close) == (INFY, Decimal("1234.05"), Decimal("1238.55"))
    assert report.isins == {INFY: "INE009A01021"}
    assert report.available_at == NOW and report.sha256 and report.url.endswith("_F_0000.csv.zip")


def test_bad_rows_are_set_aside_and_good_ones_go_on() -> None:
    row = "2026-12-21,STK,1,{isin},{symbol},{series},{o},{h},{l},{c},{v}"
    ok = {"isin": "INE000A01001", "series": "EQ", "o": 10, "h": 11, "l": 9, "c": 10, "v": 5}
    rows = [
        GOOD,
        row.format(**{**ok, "symbol": "HIGHLOW", "h": 9.5}),
        row.format(**{**ok, "symbol": "NEGATIVE", "v": -1}),
        row.format(**{**ok, "symbol": "NOISIN", "isin": "BAD"}),
        row.format(**{**ok, "symbol": "TEXT", "o": "-"}),
        row.format(**{**ok, "symbol": "TWICE"}),
        row.format(**{**ok, "symbol": "TWICE", "c": 11}),
        row.format(**{**ok, "symbol": "BOND", "series": "GB"}),
        "2026-12-21,STK,1",
    ]
    report = nse(udiff(*rows)).day(DAY)
    assert [b.instrument.symbol for b in report.bars] == ["INFY"]
    assert [r.symbol for r in report.rejected] == [
        "HIGHLOW",
        "NEGATIVE",
        "NOISIN",
        "TEXT",
        "TWICE",
        "",
    ]
    assert nse(udiff(GOOD), known_isins=set()).day(DAY).bars == []


def test_a_changed_column_a_wrong_day_and_damaged_files_are_refused() -> None:
    with pytest.raises(FileFormatError, match="ClsPric"):
        nse(udiff(GOOD, header=HEADER.replace("ClsPric", "Close"))).day(DAY)
    with pytest.raises(FileFormatError, match="2026-12-21"):
        nse(udiff(GOOD)).day(date(2026, 12, 18))
    whole = io.BytesIO()
    with zipfile.ZipFile(whole, "w") as archive:
        archive.writestr("a.csv", udiff(GOOD))
    with pytest.raises(FileFormatError, match="damaged"):
        nse(whole.getvalue()[:60]).day(DAY)
    with pytest.raises(FileFormatError, match="web page"):
        nse(b"<html>blocked</html>").day(DAY)


def test_missing_and_closed_days_are_told_apart() -> None:
    source = nse(None)
    assert source.daily([INFY], date(2026, 12, 24), date(2026, 12, 25)) == []
    assert [r.status for r in source.reports] == ["missing", "closed"]


def test_reads_the_copied_sample_files_in_both_layouts() -> None:
    new = (FIXTURES / "BhavCopy_NSE_CM_0_0_0_20240401_F_0000.csv.zip").read_bytes()
    old = (FIXTURES / "cm01JUL2020bhav.csv.zip").read_bytes()
    reliance = InstrumentId("NSE:RELIANCE")
    (april,) = nse(new).daily([reliance], date(2024, 4, 1), date(2024, 4, 1))
    (july,) = nse(old).daily([reliance], date(2020, 7, 1), date(2020, 7, 1))
    assert (april.close, july.close) == (Decimal(2925), Decimal(2510))
    assert "historical/EQUITIES/2020/JUL/cm01JUL2020bhav" in nse(old).url(date(2020, 7, 1))


def test_every_source_passes_the_contract() -> None:
    check_history_source(nse(udiff(GOOD)), INFY, DAY, DAY)
    bse = BseDailySource(lambda _: udiff(GOOD), delay=0)
    check_history_source(bse, InstrumentId("BSE:500209"), DAY, DAY)
    sample = SampleSource()
    today = sample.provider.last_session()
    check_history_source(sample, sample.instruments()[0], date(today.year, 1, 1), today)
    check_history_source(VibeSource(FakeLoader(), adjusted=True), INFY, date(2026, 12, 1), DAY)


def test_exchange_files_fill_the_store(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    assert backfill(nse(udiff(GOOD)), store, [INFY], DAY, DAY) == 1
    assert store.read("1d")[0].close == Decimal("1238.55")


LATER = datetime(2026, 12, 28, 18, 0, tzinfo=IST)
LEGACY = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP,ISIN"
OLD_ROW = "INFY,EQ,700,710,690,705,1000,01-JUL-2020,INE009A01021"


def test_an_old_layout_file_for_another_day_is_refused() -> None:
    source = nse(udiff(OLD_ROW, header=LEGACY))
    assert source.day(date(2020, 7, 1)).status == "ok"
    with pytest.raises(FileFormatError, match="2020-07-02"):
        source.day(date(2020, 7, 2))


def test_a_file_that_exists_beats_the_holiday_list(tmp_path: Path) -> None:
    christmas = date(2026, 12, 25)
    blob = udiff(GOOD.replace("2026-12-21", "2026-12-25"))
    source = NseDailySource(lambda _: blob, delay=0, clock=lambda: LATER)
    store = BarStore(tmp_path, synthetic=False)
    assert backfill(source, store, [INFY], christmas, christmas) == 1


def test_one_bad_day_does_not_lose_the_others() -> None:
    def fetch(url: str) -> bytes:
        if "20261222" in url:
            return b"<html>blocked</html>"
        day = "2026-12-23" if "20261223" in url else "2026-12-21"
        return udiff(GOOD.replace("2026-12-21", day))

    source = NseDailySource(fetch, delay=0, clock=lambda: LATER)
    bars = source.daily([INFY], DAY, date(2026, 12, 23))
    assert [b.start.date() for b in bars] == [DAY, date(2026, 12, 23)]
    assert [r.status for r in source.reports] == ["ok", "failed", "ok"]
    assert "web page" in source.reports[1].error


def test_every_day_failing_is_an_error() -> None:
    with pytest.raises(FileFormatError, match="web page"):
        nse(b"<html>blocked</html>").daily([INFY], DAY, DAY)


def test_a_stock_the_file_does_not_hold_is_named() -> None:
    source = nse(udiff(GOOD))
    tcs = InstrumentId("NSE:TCS")
    source.daily([INFY, tcs], DAY, DAY)
    assert source.reports[0].absent == [tcs]
