"""Alembic entry point. The app passes its own connection; the command line opens one."""

from __future__ import annotations

import asyncio

from alembic import context
from harness_research import metadata as research_metadata
from sqlalchemy import Connection

from harness_api.db import Base, create_engine
from harness_api.settings import Settings


def run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=[Base.metadata, research_metadata],
        compare_type=True,
        # The monthly partitions of bars are made by add_bars_month, not by a migration.
        include_name=lambda name, kind, _: kind != "table" or not (name or "").startswith("bars_"),
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_from_command_line() -> None:
    engine = create_engine(Settings().database_url.get_secret_value())
    async with engine.begin() as connection:
        await connection.run_sync(run)
    await engine.dispose()


given: Connection | None = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    asyncio.run(run_from_command_line())
