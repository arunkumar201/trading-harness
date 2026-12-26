"""Whether all paper accounts are in order, for ``/readyz``."""

from __future__ import annotations

import asyncio
import time
from typing import Literal

import structlog
from sqlalchemy.exc import SQLAlchemyError

from harness_api.context import FIRST_ORGANISATION, Caller, acting_as
from harness_api.db import is_database_down
from harness_api.http import ApiError
from harness_api.paper import PaperAccounts
from harness_api.trader_accounts import AccountKey

log = structlog.get_logger("harness_api.readiness")

BooksState = Literal["ok", "pending", "differences", "unreadable", "unknown"]
_FROM_BEST: tuple[BooksState, ...] = ("ok", "pending", "differences", "unreadable", "unknown")
_KEEP_SECONDS = 10.0
_KEEP_BAD_SECONDS = 1.0  # so that it doesn't outlast the trouble
_WITHIN_SECONDS = 2.0  # a container is asked with a limit of 3
_AT_ONCE = 5


class OtherAccounts:
    """The books of every account but that of the first organisation, which has a line of its own.

    Health checks ask every few seconds and anybody may ask, so an answer is kept for a while.
    """

    def __init__(self, papers: PaperAccounts) -> None:
        self._papers = papers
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
        at, state = self._found
        keep = _KEEP_SECONDS if state == "ok" else _KEEP_BAD_SECONDS
        return state if time.monotonic() - at <= keep else None

    async def _look(self) -> BooksState:
        places = asyncio.Semaphore(_AT_ONCE)

        async def books_of(key: AccountKey) -> BooksState:
            paper = self._papers.open(key)
            async with places:
                with acting_as(Caller(organisation_id=key.organisation)):
                    try:
                        _, _, books = await paper.look()
                    except ApiError as error:
                        if error.status != 409:
                            raise
                        return "ok"  # its owner left just now
            if books.status != "ok":
                log.warning("account_not_ready", account=paper.account_id, books=books.status)
            return books.status

        try:
            async with asyncio.timeout(_WITHIN_SECONDS):
                first = AccountKey(FIRST_ORGANISATION)
                others = [key for key in await self._papers.known.running() if key != first]
                states = await asyncio.gather(*map(books_of, others))
        except (SQLAlchemyError, OSError, TimeoutError) as error:
            if isinstance(error, SQLAlchemyError) and not is_database_down(error):
                log.exception("accounts_not_checked")
            return "unknown"
        return max(states, key=_FROM_BEST.index, default="ok")
