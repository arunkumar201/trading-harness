"""Technical indicators: which there are, their values for one stock, and a scan of every stock."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query
from harness.indicators import (
    CATALOGUE_VIEW,
    IndicatorList,
    IndicatorScan,
    IndicatorSeries,
    indicator_series,
    intraday_series,
    parse_columns,
    parse_filters,
    parse_many,
    scan,
)
from harness.indicators.bars import DailyInterval, Interval
from harness.market import NoPrices, UnknownSymbol
from harness_market.session import IST
from starlette.responses import Response

from harness_api.http import ApiError, dumps, json_response
from harness_api.listings.search import stored_bse
from harness_api.routes import (
    VIEWER,
    App,
    Id,
    api_dependencies,
    api_errors,
    listing_of,
    live_feed,
    refuse_unpriced,
)

api = APIRouter(
    prefix="/api/v1/market",
    responses=api_errors,
    dependencies=[*api_dependencies, VIEWER],
    tags=["market"],
)

Text = Annotated[str, Query(max_length=200)]
MOST = 10
"""Of indicators, filters and columns in one request, so that one can't hold the server long."""


@api.get("/indicators", response_model=IndicatorList)
async def indicators() -> Response:
    """Every indicator with its settings and lines."""
    return json_response(CATALOGUE_VIEW)


@api.get("/indicators/{symbol}", response_model=IndicatorSeries)
async def indicator_values(
    app: App,
    symbol: Id,
    indicator: Annotated[
        list[Text],
        Query(min_length=1, max_length=MOST, examples=[["rsi", "ema:length=50"]]),
    ],
    interval: Interval = "1d",
    days: Annotated[int, Query(ge=1, le=3650)] = 180,
) -> Response:
    """Repeat ``indicator`` for several. Below a day, today's bars from the live feed, whatever
    ``days``."""
    symbol, specs = listing_of(symbol), parse_many(indicator)
    # The same prices as the chart: stored BSE prices are by scrip code, apart from the price list.
    provider, stored_as = await stored_bse(app, symbol) or (app.provider, symbol)
    try:
        if interval in ("1m", "5m", "15m", "1h"):
            series = live_feed(app).bars(symbol, interval)
            rows = series["bars"]
            found = await asyncio.to_thread(
                intraday_series,
                provider,
                stored_as,
                specs,
                interval=interval,
                rows=rows,
                days=[row["time"].astimezone(IST).date() for row in rows],
                meta=series["meta"],
            )
            return json_response(found.model_copy(update={"symbol": symbol}))

        def compute() -> bytes:
            found = indicator_series(provider, stored_as, specs, interval=interval, days=days)
            return dumps(found.model_copy(update={"symbol": symbol}))

        key = f"indicators:{symbol}:{interval}:{days}:{' '.join(spec.text for spec in specs)}"
        return json_response(await app.market_cache.get(key, compute))
    except (UnknownSymbol, NoPrices) as error:
        await refuse_unpriced(app, symbol, error)


@api.get("/indicator-scan", response_model=IndicatorScan)
async def indicator_scan(
    app: App,
    filter: Annotated[
        list[Text], Query(max_length=MOST, examples=[["rsi < 30", "close > sma:length=200"]])
    ] = [],  # noqa: B006 - FastAPI copies it for each request
    column: Annotated[list[Text], Query(max_length=MOST, examples=[["macd.histogram"]])] = [],  # noqa: B006 - as above
    interval: DailyInterval = "1d",
    limit: Annotated[int, Query(ge=1, le=5000)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Response:
    """The stocks whose newest bar passes every ``filter``, with the values it was judged by."""
    filters, columns = parse_filters(filter), parse_columns(column)
    if not filters and not columns:
        raise ApiError(422, "invalid_request", "Give at least one filter or column.")
    texts = [one.text for one in filters] + ["|"] + [str(c) for c in columns]
    return json_response(
        await app.market_cache.get(
            f"indicator-scan:{interval}:{limit}:{offset}:{';'.join(texts)}",
            lambda: dumps(
                scan(
                    app.provider,
                    filters,
                    columns=columns,
                    interval=interval,
                    limit=limit,
                    offset=offset,
                )
            ),
        )
    )
