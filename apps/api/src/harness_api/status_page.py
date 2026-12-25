"""The status page: each part of the app and how fresh its data is, in words a customer can use."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from harness.calendar import IST
from harness.tools import Health, ToolError
from harness_market.session import CalendarGap
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from harness_api import account_checks
from harness_api.data_status import late_at, trading_days
from harness_api.db import ForecastRow, JobRow, WorldEventRow, is_up
from harness_api.schemas import DataFreshness, StatusPart, StatusView
from harness_api.services import Services
from harness_api.worker.queue import JobStatus

State = Literal["ok", "limited", "down", "off"]
_STATES: dict[Health, State] = {
    Health.OK: "ok",
    Health.DEGRADED: "limited",
    Health.DOWN: "down",
    Health.NOT_CONFIGURED: "off",
}
_WAITS_TOO_LONG = timedelta(minutes=10)
_LIVE_IS_OLD = timedelta(minutes=2)
_SAID_ALREADY = {"app", "paper"}
_BOOKS = {
    "pending": "The books are still being checked, so no order is taken yet.",
    "differences": "The books don't match, so paper trading is stopped until someone looks at it.",
    "unreadable": "The paper account can't be read, so paper trading is stopped.",
    "unknown": "The paper account can't be reached, so paper trading is stopped.",
}


async def status_view(app: Services, trading: dict[str, Any]) -> StatusView:
    """``trading`` is what ``/services`` says about it."""
    now = datetime.now(UTC)
    database, cache, connectors, work, check, data = await asyncio.gather(
        is_up(app.engine),
        app.cache.state(),
        app.registry.statuses(),
        _work(app, now),
        _account_check(app, now),
        _data(app, now),
    )
    parts = [
        StatusPart(key="app", title="The app", state="ok", detail="It answers."),
        StatusPart(
            key="database",
            title="Saved data",
            state="ok" if database else "down",
            detail="Orders, chats and settings are saved."
            if database
            else "The database can't be reached. Nothing can be saved until it is back.",
        ),
        _trading_part(trading),
        *(
            StatusPart(key=s.name, title=s.title, state=_STATES[s.health], detail=s.detail)
            for s in connectors
            if s.name not in _SAID_ALREADY
        ),
        StatusPart(
            key="assistant",
            title="Assistant",
            state="ok" if app.chat_model_name else "limited",
            detail="An AI model answers."
            if app.chat_model_name
            else "No AI model is connected. It answers common questions by fixed rules.",
        ),
        work,
        *check,
    ]
    if cache != "not_configured":
        parts.append(
            StatusPart(
                key="cache",
                title="Fast memory",
                state="ok" if cache == "ok" else "limited",
                detail="Working."
                if cache == "ok"
                else "It doesn't answer. The app still works, but slower, and prices may stop.",
            )
        )
    broken = any(part.state == "down" for part in parts)
    limited = any(part.state == "limited" for part in parts) or any(
        item.state == "late" for item in data
    )
    return StatusView(
        overall="down"
        if not database
        else "problems"
        if broken
        else "limited"
        if limited
        else "ok",
        checked_at=now,
        parts=parts,
        data=data,
    )


def _trading_part(trading: dict[str, Any]) -> StatusPart:
    detail = _BOOKS.get(trading["books"])
    state: State = "down" if detail else "ok"
    if detail is None and trading["state"] == "HALTED":
        state, detail = "limited", "Someone stopped trading. No new order is taken."
    elif detail is None and trading["state"] == "REDUCING":
        state, detail = "limited", "Only sells are taken now."
    return StatusPart(
        key="paper",
        title="Paper trading",
        state=state,
        detail=detail or "Orders are taken. This is practice money: none reaches a broker.",
    )


async def _work(app: Services, now: datetime) -> StatusPart:
    """Backtests, evening prices and forecasts need a worker. One that stopped leaves a queue."""

    def part(state: State, detail: str) -> StatusPart:
        return StatusPart(key="work", title="Background work", state=state, detail=detail)

    try:
        async with asyncio.timeout(2), app.sessions() as session:
            overdue = await session.scalar(
                select(func.count())
                .select_from(JobRow)
                .where(JobRow.status == JobStatus.QUEUED, JobRow.run_after < now - _WAITS_TOO_LONG)
            )
    except (SQLAlchemyError, OSError, TimeoutError):
        return part("down", "Not known, because the database can't be reached.")
    if overdue:
        return part(
            "limited",
            f"{overdue} {'job has' if overdue == 1 else 'jobs have'} waited longer than 10 "
            "minutes. Backtests, evening prices and forecasts may be late.",
        )
    return part("ok", "No backtest or evening job is waiting too long.")


async def _account_check(app: Services, now: datetime) -> list[StatusPart]:
    try:
        async with asyncio.timeout(2):
            mine = await app.papers.known.mine()
            return [await account_checks.status_part(app.sessions, now, mine.own)]
    except (SQLAlchemyError, OSError, TimeoutError):
        return []  # the database has a line of its own


async def _data(app: Services, now: datetime) -> list[DataFreshness]:
    return [_daily(app, now), _live(app, now), *await _saved(app, now)]


def _daily(app: Services, now: datetime) -> DataFreshness:
    title = "Daily prices"
    try:
        meta = app.provider.meta()
    except ToolError:
        meta = None
    if meta is None or meta.as_of is None:
        return DataFreshness(
            key="daily", title=title, state="none", detail="No prices are loaded yet."
        )
    if meta.synthetic:
        return DataFreshness(
            key="daily",
            title=title,
            state="sample",
            as_of=meta.as_of,
            detail="Made-up prices for trying the app. They are no real market prices.",
        )
    expected = _expected(now)
    late = expected is not None and meta.as_of < expected
    return DataFreshness(
        key="daily",
        title=title,
        state="late" if late else "ok",
        as_of=meta.as_of,
        detail=f"The session of {_day(expected)} is missing."
        if late and expected
        else "The newest session is in.",
    )


def _expected(now: datetime) -> date | None:
    today = now.astimezone(IST).date()
    try:
        days = trading_days("nse", today - timedelta(days=14), today)
    except CalendarGap:
        return None
    return max((day for day in days if late_at(day) <= now), default=None)


def _live(app: Services, now: datetime) -> DataFreshness:
    title = "Live prices"
    if app.live is None:
        return DataFreshness(
            key="live",
            title=title,
            state="none",
            detail="Not connected. Screens show the last daily price instead.",
        )
    newest, simulated, stale = app.live.newest()
    if newest is None:
        return DataFreshness(
            key="live", title=title, state="none", detail="No price has come in yet."
        )
    if simulated:
        return DataFreshness(
            key="live",
            title=title,
            state="sample",
            at=newest,
            detail="Made-up prices that move, also when the market is closed.",
        )
    if stale:
        return DataFreshness(
            key="live",
            title=title,
            state="late",
            at=newest,
            detail="The feed is not sending. The last prices it gave are marked as old.",
        )
    old = now - newest > _LIVE_IS_OLD
    return DataFreshness(
        key="live",
        title=title,
        state="ok",
        at=newest,
        detail="No new price for a while. That is normal when the market is closed."
        if old
        else "Prices are coming in.",
    )


async def _saved(app: Services, now: datetime) -> list[DataFreshness]:
    sample = app.provider.synthetic
    try:
        async with asyncio.timeout(2), app.sessions() as session:
            made, base = (
                await session.execute(
                    select(func.max(ForecastRow.made_at), func.max(ForecastRow.base_day)).where(
                        ForecastRow.is_sample == sample
                    )
                )
            ).one()
            news = await session.scalar(select(func.max(WorldEventRow.available_at)))
    except (SQLAlchemyError, OSError, TimeoutError):
        return []
    if base is None:
        forecast = DataFreshness(
            key="forecasts", title="Forecasts", state="none", detail="None has been saved yet."
        )
    else:
        forecast = DataFreshness(
            key="forecasts",
            title="Forecasts",
            state="sample" if sample else "ok",
            as_of=base,
            at=made,
            detail="Made from sample prices, so they say nothing about a real stock."
            if sample
            else "Made each evening from the daily prices.",
        )
    return [
        forecast,
        DataFreshness(
            key="news",
            title="News",
            state="none" if news is None else "ok",
            at=news,
            detail="No real news has been collected. Headlines on screen are samples."
            if news is None
            else "When the newest story came in.",
        ),
    ]


def _day(day: date) -> str:
    return f"{day.day} {day:%B}"
