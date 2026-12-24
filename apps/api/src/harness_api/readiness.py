"""Whether the paper accounts of all organisations are in order, for ``/readyz``."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Literal

import structlog
from sqlalchemy.exc import SQLAlchemyError

from harness_api.context import FIRST_ORGANISATION, Caller, acting_as
from harness_api.db import is_database_down
from harness_api.organisations import Organisations
from harness_api.paper import PaperAccounts

log = structlog.get_logger("harness_api.readiness")

BooksState = Literal["ok", "pending", "differences", "unreadable", "unknown"]
_FROM_BEST: tuple[BooksState, ...] = ("ok", "pending", "differences", "unreadable", "unknown")
_KEEP_SECONDS = 10.0
_KEEP_UNKNOWN_SECONDS = 1.0  # so that the app is ready soon after its database is back
_WITHIN_SECONDS = 2.0  # a container is asked with a limit of 3
_AT_ONCE = 5


class OtherAccounts:
    """The books of every organisation but the first, which has a line of its own.

    Health checks ask every few seconds and anybody may ask, so an answer is kept for a while.
    """

    def __init__(self, papers: PaperAccounts, organisations: Organisations) -> None:
        self._papers = papers
        self._active: Callable[[], Awaitable[Iterable[str]]] = organisations.active
        self._one = asyncio.Lock()
        self._found: tuple[float, BooksState] | None = None

    async def worst(self) -> BooksState:
        if (found := self._recent()) is not None:
            return found
        async with self._one:
            if (found := self._recent()) is None:
                found = await self._look()
                self._found = (time.monotonic(), found)
            return found

    def _recent(self) -> BooksState | None:
        if self._found is None:
            return None
        at, books = self._found
        keep = _KEEP_UNKNOWN_SECONDS if books == "unknown" else _KEEP_SECONDS
        return books if time.monotonic() - at <= keep else None

    async def _look(self) -> BooksState:
        places = asyncio.Semaphore(_AT_ONCE)

        async def books_of(organisation: str) -> BooksState:
            async with places:
                with acting_as(Caller(organisation_id=organisation)):
                    _, _, books = await self._papers.ours().look()
            if books.status != "ok":
                log.warning("account_not_ready", organisation=organisation, books=books.status)
            return books.status

        try:
            async with asyncio.timeout(_WITHIN_SECONDS):
                others = [one for one in await self._active() if one != FIRST_ORGANISATION]
                states = await asyncio.gather(*map(books_of, others))
        except (SQLAlchemyError, OSError, TimeoutError) as error:
            if isinstance(error, SQLAlchemyError) and not is_database_down(error):
                log.exception("accounts_not_checked")
            return "unknown"
        return max(states, key=_FROM_BEST.index, default="ok")
