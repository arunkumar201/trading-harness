"""The saved account without its finished orders, which have a row each in ``paper_orders``.

A finished order never changes, so its row is written once, when it ends. The document in
``paper_accounts`` then holds only the orders that may still change, and the ids of all the orders
that the account keeps, in their order. ``split`` makes that document and ``whole`` puts the
account together again. Everything else sees the whole account, as if it were saved in one piece.

An account of the version before is one document with every order in it. It is read as it is, and
its next change saves it the new way in one transaction, which first makes sure that each finished
order has its row. An account whose finished orders can't all be found is not opened at all.

**To go back to the version before.** That version refuses the new document: it keeps trading
stopped and loses nothing, but the app is not ready then. ``infra/deploy/deploy.sh`` first gives it
the document that it knows, also when a release fails and it goes back by itself. By hand, with
the code or the image of *this* version:

1. Stop what changes accounts: ``docker compose stop core api worker``
2. ``docker compose run --rm --no-deps core python -m harness_api.core.document --join``
   (without Docker: ``uv run --all-packages python -m harness_api.core.document --join``)
3. Start the version before.

The command changes no order, balance or version number, and may be run again.

An account that has, or ever had, another currency than rupees can't go back to a version that knows
only rupees, with or without this command: the older one refuses it and its trading stays stopped,
rather than taking dollars for rupees. The same goes for an account that has been in the US market
and a version that knows only Indian days.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from harness.orders import TRANSITIONS
from harness.paper import CURRENCIES_VERSION, MARKETS_VERSION, STATE_VERSION
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import Caller, acting_as
from harness_api.db import (
    OrganisationRow,
    PaperAccountRow,
    PaperOrderRow,
    Sessions,
    create_engine,
    create_sessions,
)
from harness_api.settings import Settings

_SPLIT = {STATE_VERSION: 3, CURRENCIES_VERSION: 5, MARKETS_VERSION: 7}
"""The version of the split document by that of the whole one. ``PaperAccount`` refuses these."""
_WHOLE = {split: whole for whole, split in _SPLIT.items()}
_ENDS = frozenset(state.value for state, after in TRANSITIONS.items() if not after)
State = dict[str, Any]


class LostOrders(ValueError):
    """The document names finished orders that have no such row."""


def finished(order: Mapping[str, Any]) -> bool:
    """Whether a saved order can't change any more. Version 1 of the account doesn't say."""
    return order.get("state") in _ENDS


def finished_in(state: Mapping[str, Any]) -> dict[str, State]:
    """The same for all of them, written out because each change of an account asks it."""
    return {o["id"]: o for o in state.get("orders", ()) if o.get("state") in _ENDS}


def split(state: State) -> State:
    """What to save for ``state``, whose finished orders must have their rows by the commit."""
    return {
        **state,
        "version": _SPLIT[state["version"]],
        "orders": [order for order in state["orders"] if order.get("state") not in _ENDS],
        "order_ids": [order["id"] for order in state["orders"]],
    }


async def whole(
    session: AsyncSession,
    account_id: str,
    document: State,
    known: Mapping[str, State] | None = None,
) -> State:
    """The account that was saved as ``document``, whichever way it was saved.

    ``known`` are finished orders by id that were read or saved before, so that only the others are
    read. Raises ``LostOrders``.
    """
    if (version := _WHOLE.get(document.get("version", 0))) is None:
        return document
    working = {order["id"]: order for order in document["orders"]}
    ended = {i: known[i] for i in document["order_ids"] if i in known} if known else {}
    missing = [i for i in document["order_ids"] if i not in working and i not in ended]
    if missing:
        ended |= {
            i: order
            for i, order in (await copies(session, account_id, missing)).items()
            if finished(order)
        }
    if lost := [i for i in missing if i not in ended]:
        raise LostOrders(f"{account_id} is missing finished orders: {', '.join(lost)}")
    if extra := sorted(working.keys() - set(document["order_ids"])):
        raise LostOrders(f"{account_id} doesn't name its orders {', '.join(extra)}")
    state = {
        **document,
        "version": version,
        "orders": [working.get(i) or ended[i] for i in document["order_ids"]],
    }
    del state["order_ids"]
    return state


async def copies(session: AsyncSession, account_id: str, ids: Sequence[str]) -> dict[str, State]:
    """The rows of these orders, as the account saved them."""
    rows = await session.execute(
        select(PaperOrderRow.id, PaperOrderRow.detail).where(
            PaperOrderRow.account_id == account_id, PaperOrderRow.id.in_(ids)
        )
    )
    return {row.id: row.detail for row in rows}


async def join(sessions: Sessions) -> tuple[int, int]:
    """Save every account in one piece again. Returns how many were changed, and of how many.

    An account with lost orders stays as it is. ``LostOrders`` names it once the others are done.
    """
    lost: list[str] = []
    async with sessions() as session:
        organisations = (await session.scalars(select(OrganisationRow.id))).all()
    changed = found = 0
    for organisation in organisations:
        with acting_as(Caller(organisation_id=organisation)):
            async with sessions.begin() as session:
                for row in (await session.scalars(select(PaperAccountRow))).all():
                    found += 1
                    try:
                        state = await whole(session, row.id, row.state)
                    except LostOrders as error:
                        lost.append(str(error))
                        continue
                    if state is row.state:
                        continue
                    saved = await session.execute(
                        update(PaperAccountRow)
                        .where(PaperAccountRow.id == row.id, PaperAccountRow.version == row.version)
                        .values(state=state)
                        .returning(PaperAccountRow.id)
                    )
                    if saved.first() is None:
                        raise RuntimeError(f"{row.id} was changed meanwhile. Stop the app first.")
                    changed += 1
    if lost:
        raise LostOrders("; ".join(lost))
    return changed, found


async def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m harness_api.core.document",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--join", action="store_true", required=True, help="stop the app first")
    parser.parse_args(arguments)
    engine = create_engine(Settings().database_url.get_secret_value(), 1)
    try:
        changed, found = await join(create_sessions(engine))
    finally:
        await engine.dispose()
    print(f"{changed} of {found} accounts were saved for the version before.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))


__all__ = ["LostOrders", "copies", "finished", "finished_in", "join", "split", "whole"]
