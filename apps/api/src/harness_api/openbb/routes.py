"""``/macro``: the stored series and the stocks that rules link them to. Reads our database only."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from harness_research.mapping import load_exposures
from pydantic import BaseModel
from starlette.responses import Response

from harness_api.http import ApiError, json_response
from harness_api.integrations.catalogue.openbb import ID, OpenBBSettings, shows_sample
from harness_api.integrations.routes import while_on
from harness_api.openbb.connector import SOURCE, chosen_series, summary_of
from harness_api.openbb.sample import SOURCE as SAMPLE_SOURCE
from harness_api.openbb.sample import SampleStore, sample_series
from harness_api.openbb.series import Group, Series
from harness_api.openbb.store import MacroStore
from harness_api.routes import VIEWER, App, Id
from harness_api.services import Services

NOTICE = (
    "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank "
    "of St. Louis."
)
TERMS = "https://fred.stlouisfed.org/docs/api/terms_of_use.html"
_WAYS: dict[int, Literal["up", "down", "unclear"]] = {1: "up", -1: "down"}

router = APIRouter(tags=["intelligence"], dependencies=[])


class MacroSeries(BaseModel):
    id: str
    title: str
    group: Group
    unit: str
    every: Literal["day", "month"]
    owner: str
    day: date | None
    value: float | None
    previous: float | None
    recent: list[float]
    known_at: datetime | None
    old: bool
    """There should be a newer value by now."""


class MacroMeta(BaseModel):
    source: str
    notice: str
    terms_url: str
    synthetic: bool = False
    """All of the numbers are made up."""


class MacroList(BaseModel):
    series: list[MacroSeries]
    meta: MacroMeta


class MacroPoint(BaseModel):
    date: date
    value: float


class MacroLink(BaseModel):
    """A hand-written rule: what a rise of the series could mean. No forecast."""

    symbol: str | None
    sector: str | None
    when_up: Literal["up", "down", "unclear"]
    strength: str
    reason: str
    source_url: str


class MacroDetail(BaseModel):
    series: MacroSeries
    points: list[MacroPoint]
    corrected: int
    links: list[MacroLink]
    meta: MacroMeta


_META = MacroMeta(source=SOURCE, notice=NOTICE, terms_url=TERMS)
_SAMPLE_META = MacroMeta(
    source=SAMPLE_SOURCE, notice="All of these numbers are made up.", terms_url="", synthetic=True
)
_USE = [VIEWER, while_on(ID)]


def _shown(app: Services) -> tuple[list[Series], MacroStore | SampleStore, MacroMeta]:
    """The series that an admin chose, where their values are and what to say with them."""
    groups = app.integrations.settings(ID, OpenBBSettings).groups()
    if shows_sample(app.settings):
        return sample_series(groups), SampleStore(), _SAMPLE_META
    return chosen_series(groups), MacroStore(app.sessions), _META


@router.get("/macro/series", response_model=MacroList, dependencies=_USE)
async def macro_series(app: App) -> Response:
    """Those that an admin chose, also before their first value."""
    asked, store, meta = _shown(app)
    today = datetime.now(UTC).date()
    since = today - timedelta(days=1200)
    stored = await store.read_many([one.id for one in asked], since)
    rows = [MacroSeries(**summary_of(one, stored[one.id], today)) for one in asked]
    return json_response(MacroList(series=rows, meta=meta))


@router.get("/macro/series/{id}", response_model=MacroDetail, dependencies=_USE)
async def macro_one(
    app: App, id: Id, days: Annotated[int, Query(ge=30, le=3650)] = 365
) -> Response:
    asked, store, meta = _shown(app)
    series = next((one for one in asked if one.id == id), None)
    if series is None:
        raise ApiError(404, "not_found", "There is no such macro series.")
    today = datetime.now(UTC).date()
    stored = await store.read(series.id, today - timedelta(days=days))
    rules = await asyncio.to_thread(load_exposures) if series.factor else []
    return json_response(
        MacroDetail(
            series=MacroSeries(**summary_of(series, stored, today)),
            points=[MacroPoint(date=point.day, value=point.value) for point in stored.points],
            corrected=stored.corrected,
            links=[
                MacroLink(
                    symbol=rule.stock,
                    sector=rule.sector,
                    when_up=_WAYS.get(int(rule.direction), "unclear"),
                    strength=str(rule.strength),
                    reason=rule.reason,
                    source_url=rule.source,
                )
                for rule in rules
                if rule.factor == series.factor
            ],
            meta=meta,
        )
    )
