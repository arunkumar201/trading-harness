"""Row security of PostgreSQL: the second lock on a customer's rows, after ``harness_api.tenancy``.

Each transaction says whose work it does (``app.organisation_id``) and, for the few jobs of the app
itself, why it looks at more (``app.across``). A transaction that says nothing sees nothing.

The app's own login owns the tables, and an owner skips row security unless it is forced. So it is
forced, except inside a migration, which has to reach every row (``lifted``). A superuser skips it
always: the app must never sign in as one.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

FIRST = "default"
_MINE = "current_setting('app.organisation_id', true)"
_ACROSS = "current_setting('app.across', true)"


def isolate(table: str, *, purpose: str | None = None, unowned: str | None = None) -> None:
    """Let a transaction reach only the rows of its organisation.

    ``purpose`` is the one job of the app that may see all rows of this table. Rows without an
    organisation are ``"everyone's"`` to read, or the ``"first"`` organisation's.
    """
    owner = f"COALESCE(organisation_id, '{FIRST}')" if unowned == "first" else "organisation_id"
    ours = f"{owner} = {_MINE}"
    if purpose is not None:
        ours += f" OR {_ACROSS} = '{purpose}'"
    seen = f"{ours} OR organisation_id IS NULL" if unowned == "everyone's" else ours
    op.execute(f"CREATE POLICY organisation ON {table} USING ({seen}) WITH CHECK ({ours})")
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY")


def open_up(table: str) -> None:
    """Undo ``isolate``."""
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY, DISABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY organisation ON {table}")


def same_organisation(table: str, column: str, parent: str, *, cascade: bool = False) -> None:
    """A row can only point at a row of its own organisation. The parent has an ``id``.

    Foreign keys look past row security, so without this one a row could name another's.
    """
    constraint = f"uq_organisation_{parent}"
    present = op.get_bind().scalar(
        sa.text("SELECT 1 FROM pg_constraint WHERE conname = :name"), {"name": constraint}
    )
    if not present:
        op.execute(f"ALTER TABLE {parent} ADD CONSTRAINT {constraint} UNIQUE (organisation_id, id)")
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT fk_organisation_{table}_{column} "
        f"FOREIGN KEY (organisation_id, {column}) REFERENCES {parent} (organisation_id, id)"
        f"{' ON DELETE CASCADE' if cascade else ''}"
    )


def any_organisation(table: str, column: str, parent: str) -> None:
    """Undo ``same_organisation``. The parent's constraint goes with the last one that needs it."""
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT fk_organisation_{table}_{column}")
    needed = op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM pg_constraint WHERE contype = 'f' AND confrelid = CAST(:p AS regclass) "
            "AND conname LIKE 'fk_organisation_%'"
        ),
        {"p": parent},
    )
    if not needed:
        op.execute(f"ALTER TABLE {parent} DROP CONSTRAINT uq_organisation_{parent}")


@contextmanager
def lifted(connection: sa.Connection) -> Iterator[None]:
    """Let a migration see all rows. Row security is forced again in the same transaction."""
    if connection.dialect.name != "postgresql":
        yield
        return
    for table in _secured(connection, forced=True):
        connection.execute(sa.text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
    yield
    for table in _secured(connection, forced=False):
        connection.execute(sa.text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))


def _secured(connection: sa.Connection, *, forced: bool) -> list[str]:
    return list(
        connection.scalars(
            sa.text(
                "SELECT CAST(oid AS regclass)::text FROM pg_class WHERE relrowsecurity "
                "AND relforcerowsecurity = :forced AND relnamespace = 'public'::regnamespace"
            ),
            {"forced": forced},
        )
    )
