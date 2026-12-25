"""The pass/fail gate of the lead rules, on made-up stocks whose answer is plain to see."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
from harness.market import DataMeta, Panel, ShareAction
from harness_analysis.leads import Lead, Picks, gate, rules
from harness_analysis.leads.__main__ import main
from harness_analysis.leads.evaluate import evaluate, report_text
from harness_market import (
    BarStore,
    InstrumentId,
    InstrumentMaster,
    InstrumentVersion,
    NamesFile,
    ShareActionFile,
    TimeBar,
)
from harness_market.announcements import Announcement
from harness_market.session import IST


def closes(days: int, start: str = "2025-01-01", before: int = 20) -> pd.DataFrame:
    """UP gains 1% a session and FLAT never moves, so a lead on UP beats the average of both.

    ``days`` sessions from ``start``, with ``before`` more ahead of them for the rules to read.
    """
    earlier = pd.bdate_range(end=pd.Timestamp(start) - pd.offsets.BDay(), periods=before)
    index = earlier.append(pd.bdate_range(start, periods=days))
    up = [round(100 * 1.01**n, 2) for n in range(len(index))]
    return pd.DataFrame({"UP": up, "FLAT": 100.0}, index=index)


def panel(close: pd.DataFrame) -> Panel:
    volume = close * 0 + 2_000_000.0
    return {
        "open": close,
        "high": close * 1.001,
        "low": close * 0.999,
        "close": close,
        "volume": volume,
    }


def meta(synthetic: bool = False) -> DataMeta:
    return DataMeta(
        source="Test prices", as_of=date(2026, 1, 1), adjusted=True, synthetic=synthetic
    )


def picking(symbol: str, on: pd.DatetimeIndex | None = None):
    lead = Lead(
        instrument_id=f"NSE:{symbol}",
        rank=1,
        rules=("test",),
        reasons=("a reason",),
        against=("a risk",),
        close=Decimal(100),
        invalid_below=Decimal(90),
    )

    def rule(
        panel: Panel, day: date, announcements: Sequence[Announcement], *, only: object = ()
    ) -> Picks:
        return Picks(leads=(lead,)) if on is None or pd.Timestamp(day) in on else Picks()

    return rule


def leads_and_answer(result: gate.GateResult) -> tuple[list[int], str]:
    return [judged.leads for judged in result.horizons], result.answer


# --- the range -----------------------------------------------------------------------------


def test_the_range_of_a_steady_lead_is_that_lead() -> None:
    assert gate.lower_end([(0.01,)] * 100) == pytest.approx(0.01)


def test_gains_bunched_in_a_few_days_do_not_count_as_many_wins() -> None:
    # Mean +1.1%. Drawn one lead at a time the lower end would be above zero (about +0.4%), but
    # these 20 days of gain are one event, and one draw in nine has no block that holds them.
    bunched = [(0.20,)] * 20 + [(-0.01,)] * 180
    assert gate.lower_end(bunched) == pytest.approx(-0.01)
    assert gate.lower_end(bunched) == gate.lower_end(bunched)


def test_a_day_without_a_lead_is_part_of_its_block_and_adds_nothing() -> None:
    assert gate.lower_end([(0.01, 0.01), ()] * 50) == pytest.approx(0.01)


# --- the verdict ---------------------------------------------------------------------------


def test_leads_that_beat_the_average_pass() -> None:
    result = gate.run_gate(picking("UP"), panel(closes(270)), meta())
    assert leads_and_answer(result) == ([265, 250], "pass")
    for judged in result.horizons:
        assert judged.lower is not None and judged.difference is not None
        assert 0 < judged.lower <= judged.difference


def test_leads_behind_the_average_fail() -> None:
    result = gate.run_gate(picking("FLAT"), panel(closes(270)), meta())
    assert leads_and_answer(result) == ([265, 250], "fail")


def test_a_hundred_finished_leads_are_needed_after_each_time_span() -> None:
    close = closes(270)
    judged = close.index[close.index >= "2025-01-01"]
    few = gate.run_gate(picking("UP", on=judged[:99]), panel(close), meta())
    assert leads_and_answer(few) == ([99, 99], "not enough data")
    enough = gate.run_gate(picking("UP", on=judged[:100]), panel(close), meta())
    assert leads_and_answer(enough) == ([100, 100], "pass")


def test_250_judged_sessions_are_needed_after_each_time_span() -> None:
    few = gate.run_gate(picking("UP"), panel(closes(269)), meta())
    assert leads_and_answer(few) == ([264, 249], "not enough data")
    assert [judged.lower for judged in few.horizons][1] is None
    enough = gate.run_gate(picking("UP"), panel(closes(270)), meta())
    assert leads_and_answer(enough) == ([265, 250], "pass")


@pytest.mark.parametrize(
    ("start", "answer"), [("2025-01-07", "pass"), ("2025-01-08", "not enough data")]
)
def test_the_prices_must_start_in_the_first_week_of_2025(start: str, answer: str) -> None:
    result = gate.run_gate(picking("UP"), panel(closes(400, start=start, before=0)), meta())
    assert result.answer == answer


def test_a_stock_too_thin_to_pick_does_not_lower_the_average() -> None:
    close = closes(270)
    close["THIN"] = [100 * 0.98**n for n in range(len(close))]
    prices = panel(close)
    prices["volume"]["THIN"] = 1.0
    # FLAT shows no skill: it only beats an average that holds the falling stock nobody would pick.
    result = gate.run_gate(picking("FLAT"), prices, meta())
    assert leads_and_answer(result) == ([265, 250], "fail")


def test_a_day_is_judged_only_with_20_sessions_before_it() -> None:
    close = closes(290, before=0)
    result = gate.run_gate(picking("UP"), panel(close), meta())
    assert result.report.first == close.index[20].date()
    assert leads_and_answer(result) == ([265, 250], "pass")


def test_days_before_2025_are_not_judged() -> None:
    result = gate.run_gate(picking("UP"), panel(closes(400, start="2024-01-01")), meta())
    assert result.report.first == date(2025, 1, 1)
    assert result.horizons[0].leads == 400 - len(pd.bdate_range("2024-01-01", "2024-12-31")) - 5


def test_the_gate_takes_slippage_from_the_leads_and_refuses_sample_prices() -> None:
    result = gate.run_gate(picking("UP"), panel(closes(140)), meta())
    assert result.report.slippage == 0.001
    with pytest.raises(ValueError, match="sample"):
        gate.run_gate(picking("UP"), panel(closes(140)), meta(synthetic=True))
    with pytest.raises(ValueError, match="slippage"):
        gate.run_gate(picking("UP"), panel(closes(140)), meta(), slippage=0.0005)


def test_slippage_is_taken_from_the_leads_and_from_the_average_stock() -> None:
    prices = panel(closes(8))
    free = evaluate(picking("UP"), prices, meta(), horizons=(5,)).results[0]
    paid = evaluate(picking("UP"), prices, meta(), horizons=(5,), slippage=0.001)
    result = paid.results[0]
    # Each side 0.1% worse: what comes back of a sum put in is 0.999 / 1.001 of what it was.
    for before, after in (
        (free.after_charges, result.after_charges),
        (free.average, result.average),
    ):
        assert before is not None and after is not None
        assert before - after == pytest.approx(0.002, abs=2e-4)
    assert result.before_charges == free.before_charges  # the price move itself
    assert "0.10% a side" in report_text(paid)


# --- the command ---------------------------------------------------------------------------


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    file = tmp_path / "leads.md"
    file.write_text("# Runs\n\n| Run on |\n|---|\n", encoding="utf-8")
    monkeypatch.setattr(gate, "LOG", file)
    return file


def collect(folder: Path, close: pd.DataFrame) -> None:
    """As the worker stores sessions."""
    BarStore(folder, synthetic=False).write(
        TimeBar(
            instrument=InstrumentId(f"NSE:{symbol}"),
            interval="1d",
            start=datetime.combine(day.date(), time(9, 15), IST),
            open=Decimal(str(price)),
            high=Decimal(str(price)),
            low=Decimal(str(price)),
            close=Decimal(str(price)),
            volume=2_000_000,
            source="nse",
        )
        for symbol in close.columns
        for day, price in close[symbol].dropna().items()
    )


def name(folder: Path, **isins: str) -> None:
    InstrumentMaster(
        [
            InstrumentVersion(
                instrument_uid=isin,
                exchange="NSE",
                symbol=symbol,
                isin=isin,
                name=f"{symbol} LIMITED",
                series="EQ",
                sector=None,
                tick_size=Decimal("0.05"),
                lot_size=1,
                circuit_band_pct=None,
                valid_from=date(2024, 1, 1),
                valid_to=None,
                source="test",
            )
            for symbol, isin in isins.items()
        ]
    ).to_csv(NamesFile(folder).path)


def bonuses(folder: Path, first: str = "2025-01", last: str = "2026-12") -> None:
    """One in every month, of a stock that has no price here."""
    ShareActionFile(folder).add_actions(
        (ShareAction(symbol="OTHER", ex_date=month.start_time.date(), ratio=2), "bonus")
        for month in pd.period_range(first, last, freq="M")
    )


def store(folder: Path, days: int = 270) -> Path:
    collect(folder, closes(days))
    name(folder, UP="INE001A01010", FLAT="INE002A01010")
    bonuses(folder)
    return folder


def run(folder: Path, *more: str) -> int:
    return main(["--data", "bhavcopy", "--folder", str(folder), "--gate", *more])


def rows(log: Path) -> list[list[str]]:
    lines = log.read_text(encoding="utf-8").splitlines()[4:]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]


@pytest.mark.parametrize(
    ("symbol", "days", "code", "answer"),
    [("UP", 270, 0, "pass"), ("FLAT", 270, 1, "fail"), ("UP", 140, 2, "not enough data")],
)
def test_each_answer_has_its_exit_code_and_one_row(
    tmp_path: Path,
    log: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    symbol: str,
    days: int,
    code: int,
    answer: str,
) -> None:
    monkeypatch.setattr(rules, "pick", picking(symbol))
    assert run(store(tmp_path, days)) == code
    assert f"Result: {answer}" in capsys.readouterr().out
    ((_, rule, slippage, news, first, last, data, code_version, result),) = rows(log)
    assert (rule, slippage, news, result) == ("all", "0.10%", "none", answer)
    assert (first, last) == ("2025-01-01", str(closes(days).index[-1].date()))
    assert len(data) == len(code_version) == 16


def test_a_failed_run_stays_when_a_later_one_passes(
    tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = store(tmp_path)
    monkeypatch.setattr(rules, "pick", picking("FLAT"))
    assert run(folder, "--rule", "breakout") == 1
    first = log.read_text(encoding="utf-8")
    monkeypatch.setattr(rules, "pick", picking("UP"))
    assert run(folder) == 0
    assert log.read_text(encoding="utf-8").startswith(first)
    assert [(row[1], row[-1]) for row in rows(log)] == [("breakout", "fail"), ("all", "pass")]
    assert rows(log)[0][6] == rows(log)[1][6]  # the same prices have the same version


def test_the_row_holds_no_price(tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "pick", picking("UP"))
    run(store(tmp_path))
    written = log.read_text(encoding="utf-8").splitlines()[4]
    assert "₹" not in written and "UP" not in written and "100.0" not in written


def test_one_rule_can_be_tested_alone(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--rule", "breakout", "--start", "2026-10-01", "--end", "2026-10-09"]) == 0
    printed = capsys.readouterr().out
    assert "Rule: breakout" in printed
    assert "0.10% a side" in printed  # the default of the command


def test_a_fund_that_did_not_trade_on_the_last_day_is_still_left_out(
    tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    close = closes(140)
    close["ETF"] = 100.0
    close.iloc[-1, close.columns.get_loc("ETF")] = float("nan")
    collect(tmp_path, close)
    name(tmp_path, UP="INE001A01010", FLAT="INE002A01010", ETF="INF003A01010")
    bonuses(tmp_path)
    monkeypatch.setattr(rules, "pick", picking("UP"))
    run(tmp_path)
    assert "2 stocks" in capsys.readouterr().out


@pytest.mark.parametrize(
    "arguments",
    [
        [],  # sample prices
        ["--data", "bhavcopy"],  # no names, so funds would count as stocks
        ["--data", "bhavcopy", "--start", "2025-06-01"],
        ["--data", "bhavcopy", "--end", "2025-06-01"],
        ["--data", "bhavcopy", "--slippage", "0.05"],
        ["--data", "bhavcopy", "--slippage", "nan"],
        ["--data", "bhavcopy", "--rule", "no-such-rule"],
    ],
)
def test_a_refusal_is_never_taken_for_an_answer(
    tmp_path: Path, log: Path, arguments: list[str]
) -> None:
    collect(tmp_path, closes(140))
    if arguments[2:]:
        name(tmp_path, UP="INE001A01010", FLAT="INE002A01010")
    before = log.read_text(encoding="utf-8")
    try:
        code: object = main([*arguments, "--folder", str(tmp_path), "--gate"])
    except SystemExit as stopped:
        code = stopped.code
    assert code == 3
    assert log.read_text(encoding="utf-8") == before


def test_a_run_that_breaks_or_cannot_be_written_down_is_no_fail(
    tmp_path: Path,
    log: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(*_: object, **__: object) -> Picks:
        raise RuntimeError("boom")

    folder = store(tmp_path)
    monkeypatch.setattr(rules, "pick", broken)
    assert run(folder) == 3
    monkeypatch.setattr(rules, "pick", picking("UP"))
    monkeypatch.setattr(gate, "LOG", tmp_path / "missing.md")
    assert run(folder) == 3
    assert "Result:" not in capsys.readouterr().out
    assert not (tmp_path / "missing.md").exists()


@pytest.mark.parametrize(
    "loaded",
    [
        [],  # no file at all
        [("2025-01", "2025-03"), ("2025-05", "2025-12")],  # April is missing
        [("2025-06", "2025-07")],  # only what an evening job fetched lately
    ],
)
def test_no_answer_while_a_month_has_no_split_or_bonus_loaded(
    tmp_path: Path,
    log: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    loaded: list[tuple[str, str]],
) -> None:
    collect(tmp_path, closes(140))  # to July 2025
    name(tmp_path, UP="INE001A01010", FLAT="INE002A01010")
    for first, last in loaded:
        bonuses(tmp_path, first, last)
    monkeypatch.setattr(rules, "pick", picking("UP"))
    before = log.read_text(encoding="utf-8")
    assert run(tmp_path) == 3
    assert "splits or bonuses" in capsys.readouterr().err
    assert log.read_text(encoding="utf-8") == before


def test_the_runs_file_of_the_repo_says_what_it_leaves_open() -> None:
    text = gate.LOG.read_text(encoding="utf-8")
    assert "| First day | Last day |" in text
    assert "count as two" in text
    assert "never removed" in text
    assert text.endswith("|\n")  # the next run is added under the table
