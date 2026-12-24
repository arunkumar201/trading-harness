"""The checks after a restore: audit chain, ledger balance and row counts."""

import asyncio
from types import SimpleNamespace
from typing import Any, cast

from harness.paper import PaperAccount
from harness_api.audit import verify
from harness_api.context import Caller, acting_as
from harness_api.db import OrganisationRow, PaperAccountRow, create_engine, create_sessions
from sqlalchemy import select, text


async def main() -> int:
    engine = create_engine("postgresql+asyncpg://harness@127.0.0.1:5432/harness")
    sessions = create_sessions(engine)
    audit = await verify(sessions)
    print(f"audit {'ok' if audit.ok else 'BROKEN'}: {audit.rows} rows. {audit.detail}")
    ok = audit.ok
    async with sessions() as session:
        accounts = []
        for organisation in (await session.scalars(select(OrganisationRow.id))).all():
            with acting_as(Caller(organisation_id=organisation)):
                accounts += (await session.scalars(select(PaperAccountRow))).all()
        for row in sorted(accounts, key=lambda account: account.id):
            try:
                # Reading the books needs no prices, only which kind of prices they were.
                provider = cast("Any", SimpleNamespace(synthetic=row.state["synthetic"]))
                account = PaperAccount.from_state(row.state, provider, account_id=row.id)
                differences = [str(d) for d in account.reconcile()]
            except Exception as error:
                differences = [f"unreadable: {error!r}"]
            ok = ok and not differences
            cash = row.state.get("cash")
            verdict = "BROKEN " + "; ".join(differences) if differences else "the books agree"
            print(f"ledger {'BROKEN' if differences else 'ok'}: {row.id} cash {cash}, {verdict}")
        tables = await session.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        )
        for table in tables.all():
            count = await session.scalar(text(f'SELECT count(*) FROM "{table}"'))  # noqa: S608
            print(f"rows {table} {count}")
    await engine.dispose()
    return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
