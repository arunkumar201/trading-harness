"""Alembic entry point. The app passes its own connection; the command line opens one."""

from __future__ import annotations

import asyncio

from alembic import context
from harness_research import metadata as research_metadata
from sqlalchemy import Connection

from harness_api.db import Base, create_engine, in_the_models
from harness_api.migrations.isolation import lifted
from harness_api.settings import Settings


def run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=[Base.metadata, research_metadata],
        compare_type=True,
        include_name=in_the_models,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        # Nothing to do at most starts, and then no table is locked for it.
        if context.get_context().get_current_revision() == context.get_revision_argument():
            return
        with lifted(connection):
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
