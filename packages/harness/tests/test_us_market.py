from __future__ import annotations

from datetime import time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from harness.domain import InstrumentId
from harness.market import SyntheticProvider
from harness.markets import MARKETS, get_market, market_of, open_markets
from harness.orders import OrderTicket
from harness.paper import PaperAccount
from harness.testing import FrameProvider, frame
from harness.tools import ToolError


@pytest.fixture
def us_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")


@pytest.mark.parametrize("value", [None, "", "false", "1", "yes"])
def test_the_us_market_is_closed_unless_the_setting_says_true(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.delenv("US_SAMPLE_MARKET", raising=False)
    if value is not None:
        monkeypatch.setenv("US_SAMPLE_MARKET", value)
    assert open_markets() == MARKETS
    for name in ("NYSE:HARBYLUX", "NASDAQ:COBALTYN"):
        with pytest.raises(ValueError, match="instrument id looks like"):
            InstrumentId(name)


@pytest.mark.usefixtures("us_open")
def test_what_the_us_markets_are() -> None:
    assert tuple(open_markets()) == ("NSE", "BSE", "NYSE", "NASDAQ")
    for code in ("NYSE", "NASDAQ"):
        market = get_market(code)
        assert market is market_of(f"{code}:HARBYLUX")
        assert (market.country, market.currency) == ("US", "USD")
        assert market.time_zone == ZoneInfo("America/New_York")
        assert (market.opens, market.closes) == (time(9, 30), time(16, 0))
        assert (market.settlement_days, market.price_step) == (1, Decimal("0.01"))
        assert not market.real_prices_allowed
        assert not market.takes_orders


@pytest.mark.usefixtures("us_open")
def test_a_us_name_keeps_its_exchange_and_never_becomes_indian() -> None:
    name = InstrumentId("nyse:harbylux")
    assert (name.exchange, name.symbol, name.key) == ("NYSE", "HARBYLUX", "NYSE:HARBYLUX")
    with pytest.raises(ValueError, match="only NSE and BSE"):
        name.suffixed()


@pytest.mark.usefixtures("us_open")
def test_opening_the_us_market_adds_nothing_to_the_indian_list() -> None:
    provider = SyntheticProvider()
    listed = [*provider.instruments(), *provider.bse_listings()]
    assert {i.exchange for i in listed} == {"NSE", "BSE"}


@pytest.mark.parametrize("setting", ["", "true"])
@pytest.mark.parametrize("symbol", ["NYSE:HARBYLUX", " nasdaq:cobaltyn "])
def test_no_us_share_can_be_ordered_even_with_a_price(
    monkeypatch: pytest.MonkeyPatch, setting: str, symbol: str
) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", setting)
    prices = frame({"NYSE:HARBYLUX": [64.0, 64.0], "NASDAQ:COBALTYN": [214.0, 214.0]})
    account = PaperAccount(FrameProvider(prices, 1))
    ticket = OrderTicket(symbol=symbol, side="BUY", quantity=1)
    for ask in (account.place_order, account.preview):
        with pytest.raises(ToolError, match="takes no orders here"):
            ask(ticket)
    assert account.snapshot().orders == []
