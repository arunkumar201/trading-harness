"""The command that makes real NSE files ready, run on small files in the exchange's layout.

Every company is made up, and nothing here opens a connection.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest
from harness.market import BhavcopyProvider, instruments_csv
from harness_market import InstrumentMaster
from harness_market.price_check import check_prices
from harness_market.real_data import main
from harness_market.session import IST
from oq_data.config import DataPaths

MON, TUE, WED, THU = (date(2026, 12, day) for day in (21, 22, 23, 24))
HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,"
    "ClsPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd"
)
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
ACTIONS = (
    '\ufeff"SYMBOL","COMPANY NAME","SERIES","PURPOSE","FACE VALUE","EX-DATE","RECORD DATE"\n'
    '"ALPHA","Alpha Limited","EQ","Face Value Split (Sub-Division) - From Rs 10/- Per Share To '
    'Rs 2/- Per Share","10","23-Dec-2026","23-Dec-2026"\n'
    '"BETA","Beta Limited","EQ","Interim Dividend - Rs 5 Per Share","10","23-Dec-2026","-"\n'
)


@pytest.fixture(autouse=True)
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    def no_network(*_: object, **__: object) -> None:
        raise AssertionError("This must not open a connection.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    monkeypatch.setenv("OPENQUANT_DATA_DIR", str(tmp_path / "store"))
    return tmp_path / "store"


def saved(folder: Path, name: str, text: str) -> str:
    file = folder / name
    file.write_text(text, encoding="utf-8")
    return str(file)


def day_file(folder: Path, day: date, closes: dict[str, float], source: str = "NSE") -> str:
    rows = [
        f"{day},{day},CM,{source},STK,{n},INE{n:03d}A01010,{symbol},EQ,"
        f"{close},{close},{close},{close},{close},1000,1,1"
        for n, (symbol, close) in enumerate(closes.items(), 1)
    ]
    file = folder / f"downloaded {day:%d}.zip"  # the name says nothing
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("prices.csv", "\n".join([HEADER, *rows]))
    file.write_bytes(packed.getvalue())
    return str(file)


def closes_of(symbol: str) -> list[float]:
    return [bar.close for bar in BhavcopyProvider().bars(symbol)[0]]


def test_a_split_shows_no_false_fall(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = [
        day_file(tmp_path, day, {"ALPHA": alpha, "BETA": 50})
        for day, alpha in ((MON, 1000), (TUE, 1000), (WED, 200))
    ]
    assert main(["prices", *files]) == 0
    assert closes_of("ALPHA") == [1000, 1000, 200]
    assert main(["actions", saved(tmp_path, "actions.csv", ACTIONS)]) == 0
    assert "read: 1." in capsys.readouterr().out
    assert closes_of("ALPHA") == [200, 200, 200]
    assert closes_of("BETA") == [50, 50, 50]


def test_an_action_that_cannot_be_read_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    odd = ACTIONS + '"GAMMA","Gamma","EQ","Bonus","10","23-Dec-2026","-"\n'
    assert main(["actions", saved(tmp_path, "actions.csv", odd)]) == 1
    assert "GAMMA on 2026-12-23" in capsys.readouterr().out


def test_a_list_without_a_split_never_empties_the_store(tmp_path: Path) -> None:
    main(["prices", day_file(tmp_path, WED, {"ALPHA": 200})])
    main(["actions", saved(tmp_path, "actions.csv", ACTIONS)])
    header, _, dividend, _ = ACTIONS.split("\n")
    with pytest.raises(SystemExit, match="no split or bonus"):
        main(["actions", "--replace", saved(tmp_path, "none.csv", f"{header}\n{dividend}")])
    assert len(BhavcopyProvider().share_actions(["ALPHA"], WED, WED)) == 1


def test_names_and_sectors_show_for_listed_stocks(
    tmp_path: Path, store: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["prices", day_file(tmp_path, MON, {"ALPHA": 100, "BETA": 50})])
    lists = [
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
    found = {i.symbol: (i.name, i.sector) for i in BhavcopyProvider().instruments()}
    assert found == {"ALPHA": ("ALPHA LIMITED", "Metals & Mining"), "BETA": ("BETA LIMITED", "")}
    # The same file serves INSTRUMENTS_FILE.
    master = InstrumentMaster.from_csv(instruments_csv(DataPaths(store)))
    assert master.resolve("NSE", "ALPHA", MON).lot_size == 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (f"{HEADER}\n{MON},{MON},CM,BSE,STK,1,INE001A01010,ALPHA,A,1,1,1,1,1,1,1,1", "not of NSE"),
        ("<html>blocked</html>", "web page"),
        ("Symbol,Series\nALPHA,EQ", "daily price file"),
        (HEADER, "daily price file"),
    ],
)
def test_a_file_that_is_no_nse_day_is_refused(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(SystemExit, match=message) as stopped:
        main(["prices", saved(tmp_path, "day.csv", text)])
    assert "day.csv" in str(stopped.value)


def test_the_check_names_every_gap_jump_and_missing_name(tmp_path: Path) -> None:
    prices = [
        (date(2026, 12, 17), {"ALPHA": 1000, "BETA": 50, "GONE": 9}),
        (date(2026, 12, 18), {"ALPHA": 1000}),
        (MON, {"ALPHA": 1000}),
        (WED, {"ALPHA": 200, "BETA": 51}),
    ]
    main(["prices", *(day_file(tmp_path, day, closes) for day, closes in prices)])
    evening = datetime(2026, 12, 24, 20, 0, tzinfo=IST)
    found = check_prices(BhavcopyProvider(), now=evening)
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

    main(["actions", saved(tmp_path, "actions.csv", ACTIONS)])
    assert check_prices(BhavcopyProvider(), now=evening).jumps == []


def test_todays_file_is_not_missed_before_the_evening(tmp_path: Path) -> None:
    main(["prices", day_file(tmp_path, WED, {"ALPHA": 1})])
    found = check_prices(BhavcopyProvider(), now=datetime(2026, 12, 24, 16, 0, tzinfo=IST))
    assert found.missing_days == []


def test_a_year_without_a_holiday_list_is_said_and_not_guessed(tmp_path: Path) -> None:
    main(["prices", day_file(tmp_path, THU, {"ALPHA": 1})])
    found = check_prices(BhavcopyProvider(), now=datetime(2028, 1, 5, 20, 0, tzinfo=IST))
    assert found.unchecked_years == [2028]
    assert date(2027, 1, 4) in found.missing_days
    assert not any(day.year == 2028 for day in found.missing_days)


def test_the_check_command_prints_what_it_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit, match="No NSE prices are loaded"):
        main(["check"])
    main(["prices", day_file(tmp_path, MON, {"ALPHA": 1000})])
    main(["prices", day_file(tmp_path, TUE, {"ALPHA": 200})])
    capsys.readouterr()
    assert main(["check"]) == 1
    printed = capsys.readouterr().out
    assert "ALPHA on 2026-12-22: -80.0% since 2026-12-21" in printed
    assert "No name (1)" in printed
