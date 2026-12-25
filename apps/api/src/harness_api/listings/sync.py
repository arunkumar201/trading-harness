"""Takes a list of shares into the ``listings`` table. No row is ever deleted.

Each exchange's list is checked whole and then applied in one transaction. A list that fails a check
is noted in ``listing_syncs``, and the last good one stays.

A share is found again by its ISIN, and then by its ticker: a new ticker is a rename, and a new
ISIN a split. If both changed it can't be told apart from a new share, so it is added as one and
named for review.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

import httpx
from harness.calendar import IST
from harness_market.listings import (
    ListedShare,
    ShareList,
    app_symbols,
    download_list,
    write_names,
)
from harness_market.providers.exchange_files import Fetch, FileFormatError
from sqlalchemy import select

from harness_api.db import ListingRow, ListingSyncRow, Sessions
from harness_api.worker.runner import in_thread

# Guesses, to be checked on the first real file: a first list shorter than this is cut short, and so
# is a later one that lost more than this part of the last good one.
MINIMUM = {"NSE": 1500, "BSE": 2500}
MAX_DROP = 0.05
DELISTED_AFTER = 5  # good syncs, each on a day of its own, that a share was missing from


@dataclass
class Report:
    """What one exchange's list changed, or would change."""

    exchange: str
    counts: dict[str, int] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    """Shares added as new that may be an old one, for a person to look at."""
    refused: str | None = None


async def from_upstox(
    sessions: Sessions,
    exchange: str,
    *,
    fetch: Fetch | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> Report:
    """Download one exchange's list and take it in. A network error is noted and raised."""
    now = now or datetime.now(IST)
    today = now.astimezone(IST).date()
    try:
        found = await in_thread(download_list, exchange, fetch)
    except FileFormatError as error:
        if not dry_run:
            await _note_refused(sessions, exchange, "upstox", today, str(error), now)
        return Report(exchange, refused=str(error))
    except httpx.HTTPError as error:
        if not dry_run:
            why = f"The file was not downloaded ({type(error).__name__})."
            await _note_refused(sessions, exchange, "upstox", today, why, now)
        raise
    return await take(sessions, found, dry_run=dry_run, now=now)


async def take(
    sessions: Sessions, found: ShareList, *, dry_run: bool = False, now: datetime | None = None
) -> Report:
    """Check one exchange's list, then apply all of it or none of it."""
    now = now or datetime.now(IST)
    exchange = found.exchange
    async with sessions() as session:  # nothing is kept without the commit at the end
        good = select(ListingSyncRow).where(
            ListingSyncRow.exchange == exchange, ListingSyncRow.result == "ok"
        )
        last = await session.scalar(good.order_by(ListingSyncRow.id.desc()).limit(1))
        incoming = app_symbols(found.shares)
        why = _too_short(exchange, len(incoming), last.counts["shares"] if last else None)
        if why:
            if not dry_run:
                await _note_refused(sessions, exchange, found.source, found.file_date, why, now)
            return Report(exchange, {"shares": len(incoming)}, refused=why)
        rows = list(
            await session.scalars(select(ListingRow).where(ListingRow.exchange == exchange))
        )
        today = now.astimezone(IST).date()
        # A second good sync of a day must not count a missing share twice.
        counted = last is not None and last.at >= datetime.combine(today, time.min, IST)
        report, added = _apply(exchange, rows, incoming, found.source, today, counted)
        report.counts["rejected"] = len(found.rejected)
        if last is None:
            report.changes = []  # every share is new: the count says it
        if not dry_run:
            session.add_all(added)
            session.add(
                ListingSyncRow(
                    at=now,
                    exchange=exchange,
                    source=found.source,
                    file_date=found.file_date,
                    counts=report.counts,
                    result="ok",
                    detail="\n".join(report.review),
                )
            )
            await session.commit()
        return report


async def write_list_names(sessions: Sessions, folder: Path) -> None:
    """``names.csv``, which the price store fills blank names from. Never ``instruments.csv``."""
    query = select(ListingRow.exchange, ListingRow.symbol, ListingRow.name, ListingRow.isin)
    async with sessions() as session:
        # Of two rows with one symbol the one seen last stands last, and it wins.
        rows = await session.execute(query.order_by(ListingRow.last_seen))
        await in_thread(write_names, folder, [(r[0], r[1], r[2], r[3]) for r in rows])


def _too_short(exchange: str, shares: int, before: int | None) -> str | None:
    if before is None:
        if shares < MINIMUM[exchange]:
            return f"Only {shares} shares, and a first {exchange} list has {MINIMUM[exchange]}."
    elif shares < before * (1 - MAX_DROP):
        return f"Only {shares} shares, and the last good {exchange} list had {before}."
    return None


def _apply(
    exchange: str,
    rows: Sequence[ListingRow],
    incoming: Sequence[tuple[str, ListedShare]],
    source: str,
    today: date,
    counted: bool,
) -> tuple[Report, list[ListingRow]]:
    """Changes ``rows`` in place and returns the new ones."""
    by_isin = {row.isin: row for row in rows}
    found: list[tuple[str, ListedShare, ListingRow | None]] = [
        (symbol, share, by_isin.get(share.isin)) for symbol, share in incoming
    ]
    taken = {row.id for _, _, row in found if row}
    # Then by ticker, where it names one share on each side. A delisted share's ticker may have gone
    # to another company, so it is not looked at.
    free = [row for row in rows if row.id not in taken and row.status == "listed"]
    rows_of = Counter(row.ticker for row in free)
    shares_of = Counter(share.ticker for _, share, row in found if row is None)
    by_ticker = {row.ticker: row for row in free if row.ticker and rows_of[row.ticker] == 1}
    found = [
        (
            symbol,
            share,
            row or (by_ticker.get(share.ticker) if shares_of[share.ticker] == 1 else None),
        )
        for symbol, share, row in found
    ]
    taken = {row.id for _, _, row in found if row}
    free = [row for row in free if row.id not in taken]

    count: Counter[str] = Counter()
    report = Report(exchange)
    added: list[ListingRow] = []
    for symbol, share, row in found:
        if row is None:
            count["new"] += 1
            report.changes.append(f"new {symbol} ({share.name})")
            added.append(_new_row(symbol, share, source, today))
            report.review += [
                f"{old.symbol} and {symbol} ({share.name}) may be one share: the ticker and the "
                "ISIN both differ. They are kept apart."
                for old in free
                if (share.scrip_code and old.scrip_code == share.scrip_code)
                or old.name.casefold() == share.name.casefold()
            ]
            continue
        if row.ticker != share.ticker:
            count["renamed"] += 1
            report.changes.append(f"renamed {row.symbol} to {symbol}")
            old = [t for t in row.old_tickers if t not in (share.ticker, row.ticker)]
            row.old_tickers = [*old, row.ticker] if row.ticker else old
        if row.isin != share.isin:
            count["new_isin"] += 1
            report.changes.append(f"new ISIN of {symbol}: {row.isin} to {share.isin}")
            if row.name.casefold() != share.name.casefold():
                report.review.append(
                    f"{symbol} has a new ISIN and a new name, {row.name} to {share.name}. The "
                    "ticker may have passed to another company."
                )
        if row.status == "delisted":
            count["relisted"] += 1
            report.changes.append(f"listed again: {symbol}")
        row.symbol, row.ticker, row.isin = symbol, share.ticker, share.isin
        row.scrip_code, row.name = share.scrip_code, share.name
        row.series, row.board, row.source = share.series, share.board, source
        row.status, row.last_seen, row.missed_syncs = "listed", today, 0

    for row in rows:
        if row.id in taken or row.status != "listed":
            continue
        count["missing"] += 1
        if not counted:
            row.missed_syncs += 1
            if row.missed_syncs >= DELISTED_AFTER:
                row.status = "delisted"
                count["delisted"] += 1
                report.changes.append(f"delisted {row.symbol} ({row.name})")

    names = ("new", "renamed", "new_isin", "relisted", "missing", "delisted")
    report.counts = {"shares": len(incoming), **{name: count[name] for name in names}}
    report.counts["review"] = len(report.review)
    return report, added


def _new_row(symbol: str, share: ListedShare, source: str, today: date) -> ListingRow:
    return ListingRow(
        id=uuid.uuid4().hex,
        exchange=share.exchange,
        symbol=symbol,
        ticker=share.ticker,
        scrip_code=share.scrip_code,
        isin=share.isin,
        name=share.name,
        series=share.series,
        board=share.board,
        status="listed",
        first_seen=today,
        last_seen=today,
        missed_syncs=0,
        old_tickers=[],
        source=source,
    )


async def _note_refused(
    sessions: Sessions,
    exchange: str,
    source: str,
    file_date: date,
    why: str,
    now: datetime,
) -> None:
    async with sessions() as session, session.begin():
        session.add(
            ListingSyncRow(
                at=now,
                exchange=exchange,
                source=source,
                file_date=file_date,
                counts={},
                result="refused",
                detail=why,
            )
        )
