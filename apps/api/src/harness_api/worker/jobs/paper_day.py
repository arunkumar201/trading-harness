"""Each evening after the close, checks every paper account: books and fills.

    paper_days:2026-12-21            queues one check for each account
    paper_day:2026-12-21:<its id>    makes the check, keeps the report and records the day

The id is the organisation's for the account it shares, and a trader's account has one of its own.

The books are worked out again from the fills (``core.reconcile``). Each fill since the last check
must lie within what its stock traded at that day, in the exchange's daily file. A difference fails
the job, which raises the alert JobsFailing. The check only reads the account: what it brings level
to compare is rolled back. It waits until the day's prices are in and the account has reached the
day, and a day is checked on its own evening or never. A fill in New York is of the night before.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import orjson
import structlog
from harness.calendar import IST, SessionCalendar, close_of
from harness.market import MarketDataProvider
from harness.markets import market_abroad
from harness.money import exact, money
from harness.tools import ToolError
from sqlalchemy import select

from harness_api.account_checks import KIND, OWN
from harness_api.audit import Audit
from harness_api.core.reconcile import Difference, Report, examine
from harness_api.core.usa import american_markets
from harness_api.db import AuditRow, DomainEventRow, PaperAccountRow, Sessions
from harness_api.money_code import fingerprint
from harness_api.paper_run import CHECKED
from harness_api.tenancy import current_organisation
from harness_api.trader_accounts import TraderAccounts, account_id_of
from harness_api.worker.queue import JobQueue, NewJob, utc_now
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.paper_day")

ALL = "paper_days"
_AFTER_CLOSE = timedelta(minutes=30)  # so that the day's last trades are in
_LOOK_AGAIN = timedelta(minutes=15)
_KEEP = 50  # differences in a report; the count has them all
_CALENDAR = SessionCalendar()  # no holiday list, no check: a guessed day must not count


def _starts(day: date) -> datetime:
    return close_of(day) + _AFTER_CLOSE


def plan(now: datetime) -> list[NewJob]:
    """Only today's, so a day on which no worker ran stays without a check."""
    day = now.astimezone(IST).date()
    if not _CALENDAR.is_session(day) or now < _starts(day):
        return []
    return [NewJob(f"{ALL}:{day}", ALL, {"day": day.isoformat()})]


class PaperDays:
    def __init__(
        self,
        queue: JobQueue,
        sessions: Sessions,
        known: TraderAccounts,
        audit: Audit,
        provider: MarketDataProvider,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._queue = queue
        self._sessions = sessions
        self._known = known
        self._audit = audit
        self._provider = provider
        self._clock = clock
        self._abroad = american_markets(clock)
        self._code = fingerprint()  # now, so that it is of the code this process has loaded

    def functions(self) -> Mapping[str, JobFunction]:
        return {ALL: self._all, KIND: self._one}

    async def _all(self, run: Run) -> None:
        day, accounts = run.payload["day"], await self._known.running()
        for organisation, own, _ in accounts:
            key = f"{KIND}:{day}:{own or organisation}"
            asked = {"day": day, OWN: own} if own else {"day": day}
            await self._queue.add(NewJob(key, KIND, asked, organisation_id=organisation))
        await run.save({"accounts": len(accounts)})

    async def _one(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        now = self._clock()
        if now.astimezone(IST).date() != day or now < _starts(day):
            raise Failed(f"{day} was not checked on its evening, and is not checked later.")
        # Without the day's prices its close fills aren't booked, and there is nothing to check.
        if await in_thread(self._provider.last_session) < day:
            raise NotYet(f"The prices of {day} are not there yet.", _LOOK_AGAIN)
        own = run.payload.get(OWN, "")
        account_id = account_id_of(current_organisation(), self._provider.name, own)
        reached = await self._reached(account_id)
        if reached and reached < day:
            raise NotYet(f"The paper account has not reached {day} yet.", _LOOK_AGAIN)
        fills, up_to = await self._new_fills(account_id, day)
        report = await self._look(account_id)
        if not report.ok:
            # SQLite gives no snapshot, so a trade in between can look like a difference.
            report = await self._look(account_id)
        differences = [*report.differences, *await in_thread(self._outside_the_day, fills)]
        count = len(differences)
        await run.save(
            report.to_json()
            | {
                "fills": len(fills),
                "ok": not count,
                "difference_count": count,
                "differences": [asdict(d) for d in differences[:_KEEP]],
            }
        )
        async with self._sessions.begin() as session:
            await self._audit.add(
                session,
                CHECKED,
                target=account_id,
                after={
                    "day": day.isoformat(),
                    "difference_count": count,
                    "fills": len(fills),
                    "fills_to": up_to,
                    "sample": self._provider.synthetic,
                    "code": self._code,
                },
            )
        log.info("account_checked", account=account_id, fills=len(fills), differences=count)
        if count:
            # An operator reads this text, so it holds nothing of what is in the account.
            raise Failed(f"The account failed its evening check. Differences: {count}.")

    async def _reached(self, account_id: str) -> date | None:
        """The session that the saved account is at. None while there is no account."""
        query = select(PaperAccountRow.state).where(PaperAccountRow.id == account_id)
        async with self._sessions() as session:
            state = await session.scalar(query)
        return None if state is None else date.fromisoformat(state["session"])

    async def _new_fills(self, account_id: str, day: date) -> tuple[list[dict[str, Any]], int]:
        """The fills since the check of an earlier day, and the number of the newest event among
        them. So a second run of a day sees the same fills again. The first check of an account
        starts with its own day."""
        event = DomainEventRow
        async with self._sessions() as session:
            checks = await session.scalars(
                select(AuditRow.after)
                .where(AuditRow.action == CHECKED, AuditRow.target == account_id)
                .order_by(AuditRow.seq.desc())
            )
            earlier = (orjson.loads(after) for after in checks if after)
            last = next((check for check in earlier if check["day"] < day.isoformat()), None)
            seen = None if last is None else int(last["fills_to"])
            rows = await session.execute(
                select(event.seq, event.payload)
                .where(
                    event.account_id == account_id,
                    event.type == "OrderFilled",
                    event.seq > (seen or 0),
                )
                .order_by(event.seq)
            )
            found = [(number, payload) for number, payload in rows]
        up_to = found[-1][0] if found else seen or 0
        fills = [
            payload
            for _, payload in found
            if seen is not None or date.fromisoformat(payload["entry"]["session"]) >= day
        ]
        return fills, up_to

    def _outside_the_day(self, fills: Sequence[Mapping[str, Any]]) -> list[Difference]:
        """Fills at a price that the stock didn't trade at that day. Blocks."""
        found = []
        for each in fills:
            if self._provider.synthetic and each["order"].get("fills_in") == "PRACTICE":
                continue  # a made-up trade while the market was shut
            fill, day = each["entry"]["fill"], date.fromisoformat(each["entry"]["session"])
            symbol, price = fill["symbol"], Decimal(fill["price"])
            market = market_abroad(symbol)
            if market is not None and market.code not in self._abroad:
                continue  # closed since, so nobody has its prices any more
            what = f"{symbol} price of fill {fill['fill_id']}"
            try:
                low, high = self._traded(symbol, day)
            except ToolError:
                found.append(Difference("fills", what, f"in the prices of {day}", str(price)))
                continue
            if not low - _room(low) <= price <= high + _room(high):
                found.append(Difference("fills", what, f"from {low} to {high}", str(price)))
        return found

    def _traded(self, symbol: str, day: date) -> tuple[Decimal, Decimal]:
        """The lowest and highest price of that day, as traded."""
        if (market := market_abroad(symbol)) is not None:
            prices = self._abroad[market.code].bars(symbol, day, day)
            if not prices:
                raise ToolError(f"{symbol} has no prices on {day}.")
            return money(prices[0].low), money(prices[0].high)
        (bar,), _ = self._provider.bars(symbol, day, day)
        traded = self._provider.raw_closes([symbol], day, day).to_numpy()[0, 0]
        # Bars may be adjusted for a later split; a fill is at the price as traded.
        factor = exact(traded) / exact(bar.close)
        return money(exact(bar.low) * factor), money(exact(bar.high) * factor)

    async def _look(self, account_id: str) -> Report:
        async with self._sessions() as session:  # never committed
            return await examine(session, account_id)


def _room(price: Decimal) -> Decimal:
    """What a market order's slippage and the rounding to a tick can add beyond the day's range."""
    # shortcut: catches a price outside the day, not a wrong one inside it. Compare with the bars
    # of the minute once those are kept.
    return price / 1000 + Decimal("0.05")
