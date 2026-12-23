"""Ours, not upstream's: the copy can reach NSE and BSE data only, and no broker."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backtest.benchmark import default_benchmark
from backtest.loaders import yahoo_client
from backtest.loaders.base import normalize_declared_quote_currency
from backtest.loaders.yahoo_loader import DataLoader, is_nse_or_bse

COPY = Path(__file__).resolve().parent.parent
OTHER_MARKETS = ["AAPL.US", "00700.HK", "600519.SH", "BTC-USDT", "EURUSD=X", "GC=F", "^GSPC"]


def bars(symbol, *, interval, period1, period2):
    day = 1765424700  # 2025-12-11 03:45 UTC, the NSE open
    row = {"open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100}
    return [{"trade_date": day, **row}], "INR"


@pytest.mark.parametrize("code", OTHER_MARKETS)
def test_other_markets_are_skipped_without_a_request(monkeypatch, code):
    def no_request(*args, **kwargs):
        raise AssertionError("the loader asked for another market's symbol")

    monkeypatch.setattr(yahoo_client, "get_chart", no_request)
    assert not is_nse_or_bse(code)
    assert DataLoader().fetch([code], "2025-12-01", "2025-12-31") == {}


@pytest.mark.parametrize("code", ["INFY.NS", "500325.BO", "^NSEI"])
def test_nse_and_bse_symbols_load(monkeypatch, code):
    monkeypatch.setattr(yahoo_client, "get_chart", bars)
    frame = DataLoader().fetch([code], "2025-12-01", "2025-12-31")[code]
    assert list(frame["close"]) == [10.5]
    assert frame.attrs["quote_currency"] == "INR"


def test_intraday_bars_are_on_the_india_clock(monkeypatch):
    monkeypatch.setattr(yahoo_client, "get_chart", bars)
    frame = DataLoader().fetch(["INFY.NS"], "2025-12-11", "2025-12-11", interval="5m")["INFY.NS"]
    assert str(frame.index[0]) == "2025-12-11 09:15:00+05:30"


def test_a_quote_in_another_currency_is_refused():
    with pytest.raises(ValueError, match="INR"):
        normalize_declared_quote_currency(None, "INFY.NS", "USD")


def test_default_benchmark_is_india_only():
    assert default_benchmark(["INFY.NS", "500325.BO"], "yahoo") == "^NSEI"
    assert default_benchmark(["AAPL.US"], "yahoo") is None


@pytest.mark.parametrize(
    "module",
    [
        "backtest.engines.china_a",
        "backtest.engines._market_hooks",
        "backtest.loaders.registry",
        "backtest.loaders.yfinance_loader",
        "src.config",
        "src.data_gateway",
        "src.tools",
    ],
)
def test_left_out_modules_are_gone(module):
    path = COPY / "agent" / module.replace(".", "/")
    assert not path.with_suffix(".py").exists()
    assert not list(path.rglob("*.py"))


def test_no_broker_order_path():
    order_path = re.compile(r"(submit|place)_order|broker_api|mcp_server", re.I)
    found = [
        str(path.relative_to(COPY))
        for path in (COPY / "agent").rglob("*.py")
        if order_path.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []
