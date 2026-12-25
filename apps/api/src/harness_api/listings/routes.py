"""``/market/search`` and ``/market/listings``: every listed share, priced or not."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import ApiError, json_response
from harness_api.listings.search import (
    Exchange,
    current,
    demo_symbols,
    directory,
    price_dates,
    view,
)
from harness_api.routes import VIEWER, App, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1/market", responses=api_errors, dependencies=api_dependencies, tags=["market"]
)


@api.get("/search", response_model=schemas.ListingSearch, dependencies=[VIEWER])
async def search(
    app: App,
    q: Annotated[str, Query(max_length=100)] = "",
    exchange: Exchange | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> Response:
    """By name, ticker, scrip code or ISIN, the best match first. An empty ``q`` gives none."""
    index = await current(app)
    found = await asyncio.to_thread(index.find, q, exchange, limit) if q.strip() else []
    dates = await price_dates(app, index) if found else {}
    return json_response(
        schemas.ListingSearch(
            results=[view(entry, dates) for entry in found], directory=directory(app, index)
        )
    )


@api.get("/listings", response_model=schemas.ListingLookup, dependencies=[VIEWER])
async def lookup(
    app: App, symbols: Annotated[str, Query(min_length=1, max_length=4200)]
) -> Response:
    """Exact symbols, 100 at most, such as ``INFY,BSE:INFY``. Unknown ones are left out."""
    asked = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))
    if len(asked) > 100:
        raise ApiError(422, "invalid_request", "Ask for 100 symbols at most.")
    index = await current(app)
    dates = await price_dates(app, index)
    invented: list[str] = []
    if not app.provider.synthetic:
        made_up = demo_symbols()
        invented = [
            s for s in asked if s in made_up and s not in index.by_symbol and s not in dates
        ]
    return json_response(
        schemas.ListingLookup(
            listings=[view(index.by_symbol[s], dates) for s in asked if s in index.by_symbol],
            invented=invented,
            directory=directory(app, index),
        )
    )
