"""The scan of every stock, and the stream of readings as they change."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from harness.market import UnknownSymbol
from harness_analysis import Scan, ScanQuery
from harness_analysis.scan import Direction, SortKey
from harness_analysis.score import Signal, Trend
from starlette.responses import Response

from harness_api.analysis_stream import events
from harness_api.context import Role
from harness_api.http import ApiError, json_response
from harness_api.integrations.routes import while_on
from harness_api.routes import VIEWER, App, event_stream

WHILE_ON = [VIEWER, while_on("live_analysis")]


def router() -> APIRouter:
    api = APIRouter(tags=["analysis"])
    api.get("/analysis/scan", response_model=Scan, dependencies=WHILE_ON)(scan)
    api.get(
        "/analysis/stream",
        response_class=StreamingResponse,
        responses={
            200: {"content": {"text/event-stream": {}}, "description": "Server-sent events"}
        },
        dependencies=WHILE_ON,
    )(analysis_stream)
    return api


async def scan(
    app: App,
    signal: Signal | None = None,
    trend: Trend | None = None,
    pattern: Direction | None = None,
    sector: Annotated[str | None, Query(max_length=80)] = None,
    text: Annotated[str, Query(max_length=80)] = "",
    sort: SortKey = "score",
    descending: bool = True,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Response:
    """Every stock with a reading. ``pattern`` is the direction of its newest candlestick
    pattern."""
    query = ScanQuery(
        signal=signal,
        trend=trend,
        pattern=pattern,
        sector=sector,
        text=text,
        sort=sort,
        descending=descending,
        offset=offset,
        limit=limit,
    )
    return json_response(await app.scan.page(query))


async def analysis_stream(
    app: App, request: Request, symbols: Annotated[str | None, Query(max_length=2000)] = None
) -> Response:
    """Live analysis as it changes. ``symbols`` is a comma list; leave it out for all."""
    names = None
    if symbols:
        try:
            names = [await app.analysis.ensure(s) for s in symbols.split(",")[:100] if s.strip()]
        except UnknownSymbol as error:
            raise ApiError(404, "not_found", str(error)) from None
    return event_stream(app, request, Role.VIEWER, events(app.analysis.updates(names)))
