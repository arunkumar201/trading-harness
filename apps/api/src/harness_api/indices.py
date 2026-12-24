"""Market indices as the web app reads them."""

from __future__ import annotations

from datetime import timedelta

from harness.market import Bar, DataMeta, Instrument, MarketDataProvider
from harness_market import MarketIndex, sample_index

from harness_api import schemas
from harness_api.http import ApiError


def market_indices(provider: MarketDataProvider) -> list[MarketIndex]:
    """Real levels need a licence, and a sample beside real prices could pass for one, so then
    there is none."""
    return [sample_index(provider)] if provider.synthetic else []


def index_names(provider: MarketDataProvider) -> list[Instrument]:
    return [
        Instrument(symbol=index.symbol, name=index.name, sector="", exchange="INDEX")
        for index in market_indices(provider)
    ]


def index_list(provider: MarketDataProvider) -> schemas.IndexList:
    return schemas.IndexList(
        indices=[_view(index) for index in market_indices(provider) if index.levels]
    )


def _view(index: MarketIndex) -> schemas.IndexView:
    last = index.levels[-1]
    before = index.levels[-2].close if len(index.levels) > 1 else None
    return schemas.IndexView(
        symbol=index.symbol,
        name=index.name,
        date=last.date,
        level=last.close,
        change=None if before is None else round(last.close - before, 2),
        change_pct=None if before is None else round((last.close / before - 1) * 100, 2),
        available_at=last.available_at,
        source=index.source,
        synthetic=index.synthetic,
    )


def index_bars(provider: MarketDataProvider, symbol: str, days: int) -> schemas.BarSeries:
    index = next((i for i in market_indices(provider) if i.symbol == symbol), None)
    if index is None or not index.levels:
        raise ApiError(404, "unknown_symbol", "There are no levels for that index.")
    last = index.levels[-1].date
    since = last - timedelta(days=days)
    return schemas.BarSeries(
        symbol=symbol,
        interval="1d",
        bars=[
            Bar(date=i.date, open=i.open, high=i.high, low=i.low, close=i.close, volume=0)
            for i in index.levels
            if i.date >= since
        ],
        meta=DataMeta(
            source=index.source,
            as_of=last,
            adjusted=True,
            synthetic=index.synthetic,
            issues=["These levels are made up."] if index.synthetic else [],
        ),
    )
