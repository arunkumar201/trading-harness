"""``python -m harness_api.migrations``: brings the database to the newest version, and ends.

It signs in with the ``DATABASE_URL`` it is given. In Docker that is ``harness_migrate``, which owns
the tables; the app's own login can't change them.
"""

from __future__ import annotations

import asyncio

from harness_api.db import create_engine, migrate
from harness_api.settings import Settings


async def main() -> None:
    engine = create_engine(Settings().database_url.get_secret_value(), 1)
    try:
        await migrate(engine)
    finally:
        await engine.dispose()
    print("The database is up to date.")


asyncio.run(main())
