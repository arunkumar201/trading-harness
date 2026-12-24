"""One customer in one file: take it out, delete the customer, and bring it back from the file.

For whoever runs the server. A backup holds the whole server, so it can't bring back one customer.

    python -m harness_api.customer_file export SLUG FILE
    python -m harness_api.customer_file delete SLUG
    python -m harness_api.customer_file restore FILE

The file holds password hashes and everything private of that customer, so it is made readable for
you alone. Keep it like a backup, and delete it when it isn't needed.

``delete`` needs the login that owns the tables: in Docker, run it in ``migrate``, not in ``api``.
It only takes an organisation that was closed at least ``CLOSED_DATA_DAYS`` ago, asks for its
address again, and is for good. Its rows in the activity log stay, because no row of that log can go
without breaking the check of all others. ``restore`` brings an organisation back suspended, on a
server of the same version that doesn't have it. Not in the file: open sessions, unused links,
waiting jobs, unsent events and where alerts are sent. The activity log is, for reading,
and isn't put back.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import zipfile
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from harness_research import metadata as research_metadata
from sqlalchemy import Date, Numeric, Table, delete, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.alert_storage import file_of
from harness_api.audit import Audit
from harness_api.context import FIRST_ORGANISATION, PLATFORM, Caller, acting_as
from harness_api.db import (
    AlertMoveRow,
    Base,
    OrganisationRow,
    RecoveryCodeRow,
    Sessions,
    UserRow,
    create_engine,
    create_sessions,
)
from harness_api.settings import Settings
from harness_api.tenancy import ELSEWHERE, Tenant

FORMAT = 1
_AUDIT = "audit_log"
_SETTINGS = ("country", "home_market", "currency", "time_zone", "two_step_required")
# These end with the customer's use of this server, and mean nothing on another.
_LEFT_OUT = frozenset(
    {
        "login_sessions",
        "invitations",
        "company_login_steps",
        "jobs",
        "outbox",
        "alert_targets",
        "alert_numbers",  # the rows that come back are counted again
        "alert_leases",
        "alert_moves",
    }
)
# A number over the rows of all customers. The order is kept and the numbers are new.
_NUMBERED = frozenset(
    {"messages", "domain_events", "alert_rules", "alert_firings", "alert_deliveries"}
)
# Nobody may change a row of these. Deleting a customer is the one exception, by the tables' owner.
_APPEND_ONLY = (
    "order_events",
    "fills",
    "ledger_entries",
    "ledger_lines",
    "alert_forecasts",
    "alert_outcomes",
    "alert_thesis_events",
    "alert_model_states",
    "alert_audit",
)


class Refused(Exception):
    """Nothing was changed. The text says why."""


def customer_tables() -> list[Table]:
    """Every table with a customer's rows, parents before children."""
    mappers = [m for m in Base.registry.mappers if issubclass(m.class_, Tenant)]
    ours = {m.class_.__tablename__ for m in mappers}
    found = [table for table in Base.metadata.sorted_tables if table.name in ours]
    return found + [t for t in research_metadata.sorted_tables if t.name in ELSEWHERE]


def _plain(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)


def _value(column: Any, saved: Any) -> Any:
    """What the database takes, from what JSON holds."""
    if saved is None:
        return None
    if hasattr(column.type, "process_result_value"):  # UtcDateTime, here and in the research
        return datetime.fromisoformat(saved)
    if isinstance(column.type, Date):
        return date.fromisoformat(saved)
    if isinstance(column.type, Numeric):
        return Decimal(saved)
    return saved


class CustomerFile:
    def __init__(
        self, sessions: Sessions, audit: Audit, alerts: Path, keep: timedelta = timedelta(days=90)
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._alerts = alerts
        self._keep = keep

    async def _find(self, slug: str) -> OrganisationRow:
        async with self._sessions() as session:
            row: OrganisationRow | None = await session.scalar(
                select(OrganisationRow).where(OrganisationRow.slug == slug)
            )
        if row is None:
            raise Refused(f"There is no organisation at /o/{slug}.")
        return row

    # --- out ----------------------------------------------------------------------------------

    async def export(self, slug: str, path: Path) -> dict[str, int]:
        """Returns how many rows of each table are in the file."""
        row = await self._find(slug)
        if await asyncio.to_thread(path.exists):
            raise Refused(f"{path} is there already.")
        part = path.with_name(path.name + ".part")
        # 0600 from the first byte.
        number = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with (
                os.fdopen(number, "wb") as out,
                zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as file,
            ):
                counts = await self._write(row, file)
            part.rename(path)
        finally:
            part.unlink(missing_ok=True)
        await self._note("organisation.export", slug)
        return counts

    async def _write(self, row: OrganisationRow, file: zipfile.ZipFile) -> dict[str, int]:
        counts: dict[str, int] = {}
        with acting_as(Caller(organisation_id=row.id)):
            async with self._sessions() as session:
                if session.get_bind().dialect.name == "postgresql":  # one moment for all tables
                    await session.connection(
                        execution_options={"isolation_level": "REPEATABLE READ"}
                    )
                version = await _version(session)
                for table in customer_tables():
                    if table.name in _LEFT_OUT:
                        continue
                    query = select(table).where(_whose(table, row.id))
                    counts[table.name] = await _dump(session, file, table, query)
                codes = RecoveryCodeRow.__table__
                people = select(UserRow.id).where(UserRow.organisation_id == row.id)
                query = select(codes).where(codes.c.user_id.in_(people))
                counts["recovery_codes"] = await _dump(session, file, codes, query)
                moved = await session.get(AlertMoveRow, row.id)
        alerts = file_of(self._alerts, row.id)
        if moved is None and alerts.exists():  # else they are in the tables
            await asyncio.to_thread(_copy_alerts, alerts, file)
        about = {
            "format": FORMAT,
            "version": version,
            "made_at": datetime.now(UTC).isoformat(),
            "organisation": {
                c: getattr(row, c) for c in ("id", "slug", "name", "created_at", *_SETTINGS)
            },
            "rows": counts,
        }
        file.writestr("about.json", json.dumps(about, default=_plain, indent=2))
        return counts

    # --- away ---------------------------------------------------------------------------------

    async def delete(self, slug: str) -> dict[str, int]:
        """For good. Returns how many rows of each table went."""
        row = await self._find(slug)
        if row.id == FIRST_ORGANISATION:
            raise Refused("The first organisation can't be deleted.")
        if row.closed_at is None:
            raise Refused("Close it first, on the Organisations screen.")
        if (left := row.closed_at + self._keep - datetime.now(UTC)) > timedelta():
            raise Refused(
                f"It was closed on {row.closed_at:%d %B %Y}. Its data is kept for "
                f"{self._keep.days} days, so for {left.days + 1} more. CLOSED_DATA_DAYS sets that."
            )
        counts: dict[str, int] = {}
        with acting_as(Caller(organisation_id=row.id)):
            async with self._sessions.begin() as session:
                await _allow_changes(session, True)
                codes: Any = RecoveryCodeRow.__table__
                people = select(UserRow.id).where(UserRow.organisation_id == row.id)
                await session.execute(delete(codes).where(codes.c.user_id.in_(people)))
                for table in reversed(customer_tables()):
                    if table.name == _AUDIT:
                        continue
                    gone: Any = await session.execute(delete(table).where(_whose(table, row.id)))
                    counts[table.name] = gone.rowcount
                await session.execute(
                    text("DELETE FROM account_leases WHERE account_id LIKE :mine"),
                    {"mine": f"org-{row.id}-%"},
                )
                await _allow_changes(session, False)
                await session.execute(delete(OrganisationRow).where(OrganisationRow.id == row.id))
        alerts = file_of(self._alerts, row.id)
        for each in (alerts, *(alerts.with_name(alerts.name + end) for end in _BESIDE)):
            each.unlink(missing_ok=True)
        await self._note("organisation.delete", slug)
        return counts

    # --- back ---------------------------------------------------------------------------------

    async def restore(self, path: Path) -> str:
        """Returns the address of the organisation, which is suspended until someone opens it."""
        with zipfile.ZipFile(path) as file:
            about = json.loads(file.read("about.json"))
            if about["format"] != FORMAT:
                raise Refused("This file is of another format.")
            whose = about["organisation"]
            organisation, slug = str(whose["id"]), str(whose["slug"])
            if organisation in (FIRST_ORGANISATION, PLATFORM):
                raise Refused("The first organisation only comes back with a whole backup.")
            alerts = file_of(self._alerts, organisation)
            if alerts.exists():
                raise Refused(f"{alerts} is there already.")
            with acting_as(Caller(organisation_id=organisation)):
                async with self._sessions.begin() as session:
                    if (version := await _version(session)) != about["version"]:
                        raise Refused(
                            f"The file is from version {about['version']} of the database, and "
                            f"this one is at {version}. Restore it on a server of that version."
                        )
                    taken = await session.scalar(
                        select(OrganisationRow.slug).where(
                            (OrganisationRow.id == organisation) | (OrganisationRow.slug == slug)
                        )
                    )
                    if taken is not None:
                        raise Refused(f"There is an organisation at /o/{taken} already.")
                    now = datetime.now(UTC)
                    await session.execute(
                        insert(OrganisationRow).values(
                            id=organisation,
                            slug=slug,
                            name=whose["name"],
                            created_at=datetime.fromisoformat(whose["created_at"]),
                            suspended_at=now,
                            closed_at=None,
                            **{c: whose[c] for c in _SETTINGS},
                        )
                    )
                    for table in customer_tables():
                        if table.name not in _LEFT_OUT | {_AUDIT}:
                            await _load(session, file, table, organisation)
                    # These rows don't name a customer, so ask whose people they are for.
                    codes = RecoveryCodeRow.__table__
                    ours = select(UserRow.id).where(UserRow.organisation_id == organisation)
                    named = {
                        json.loads(line)["user_id"]
                        for line in file.read("tables/recovery_codes.jsonl").splitlines()
                    }
                    if named - set(await session.scalars(ours)):
                        raise Refused("The file has a recovery code of another customer.")
                    await _load(session, file, codes, organisation)
            if "alerts.db" in file.namelist():
                alerts.parent.mkdir(parents=True, exist_ok=True)
                alerts.write_bytes(file.read("alerts.db"))
        await self._note("organisation.restore", slug)
        return slug

    async def _note(self, action: str, slug: str) -> None:
        with acting_as(Caller(organisation_id=PLATFORM)):
            async with self._sessions.begin() as session:
                await self._audit.add(session, action, target=slug)


_BESIDE = ("-wal", "-shm", ".lock")


def _whose(table: Table, organisation: str) -> Any:
    return table.c.organisation_id == organisation


async def _version(session: AsyncSession) -> str:
    return str(await session.scalar(text("SELECT version_num FROM alembic_version")))


async def _allow_changes(session: AsyncSession, allowed: bool) -> None:
    """The tables that nobody may change have a trigger that says so. Only their owner can lift it,
    and only until this transaction ends."""
    if session.get_bind().dialect.name != "postgresql":
        raise Refused("Only PostgreSQL holds more than one organisation.")
    owns = await session.scalar(
        text("SELECT pg_has_role(relowner, 'USAGE') FROM pg_class WHERE oid = to_regclass(:table)"),
        {"table": _APPEND_ONLY[0]},
    )
    if not owns:
        raise Refused(
            "The app's own login can't delete these rows. Use the login of the migrations: docker "
            "compose run --rm migrate python -m harness_api.customer_file delete ADDRESS"
        )
    for table in _APPEND_ONLY:
        state = "DISABLE" if allowed else "ENABLE"
        await session.execute(text(f"ALTER TABLE {table} {state} TRIGGER USER"))


async def _dump(session: AsyncSession, file: zipfile.ZipFile, table: Any, query: Any) -> int:
    order = [c for c in (table.c.get("seq"), *table.primary_key.columns) if c is not None]
    count = 0
    with file.open(f"tables/{table.name}.jsonl", "w", force_zip64=True) as out:
        async for row in _rows(session, query.order_by(*order)):
            out.write(json.dumps(dict(row), default=_plain).encode() + b"\n")
            count += 1
    return count


async def _rows(session: AsyncSession, query: Any) -> AsyncIterator[Mapping[Any, Any]]:
    found = await session.stream(query.execution_options(yield_per=200))
    async for row in found.mappings():
        yield row


async def _load(
    session: AsyncSession, file: zipfile.ZipFile, table: Any, organisation: str
) -> None:
    drop = {"seq"} if table.name in _NUMBERED else set()
    batch: list[dict[str, Any]] = []
    with file.open(f"tables/{table.name}.jsonl") as lines:
        for line in lines:
            saved = json.loads(line)
            if saved.get("organisation_id", organisation) != organisation:
                raise Refused(f"The file has a row of another customer in {table.name}.")
            batch.append(
                {c.name: _value(c, saved[c.name]) for c in table.columns if c.name not in drop}
            )
            if len(batch) == 200:
                await session.execute(insert(table), batch)
                batch = []
    if batch:
        await session.execute(insert(table), batch)


def _copy_alerts(alerts: Path, file: zipfile.ZipFile) -> None:
    with TemporaryDirectory() as folder:
        copy = Path(folder) / "alerts.db"
        with closing(sqlite3.connect(alerts)) as live, closing(sqlite3.connect(copy)) as whole:
            live.backup(whole)  # also right while the API writes to it
        file.write(copy, "alerts.db")


async def run(settings: Settings, command: str, arguments: Iterable[str]) -> str:
    engine = create_engine(settings.database_url.get_secret_value(), 2)
    try:
        customers = CustomerFile(
            create_sessions(engine),
            Audit(settings.code_version),
            settings.monitoring_db,
            timedelta(days=settings.closed_data_days),
        )
        if command == "export":
            slug, path = arguments
            counts = await customers.export(slug, Path(path))
            return f"{path} has {sum(counts.values())} rows of {slug}. Only you can read it."
        if command == "delete":
            (slug,) = arguments
            counts = await customers.delete(slug)
            return f"{slug} is gone, with {sum(counts.values())} rows. Its activity log stays."
        (path,) = arguments
        slug = await customers.restore(Path(path))
        return f"{slug} is back, and suspended. Open it again on the Organisations screen."
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m harness_api.customer_file")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="one customer into a new file")
    export.add_argument("slug")
    export.add_argument("file")
    commands.add_parser("delete", help="a closed customer, for good").add_argument("slug")
    commands.add_parser("restore", help="a customer from a file").add_argument("file")
    asked = vars(parser.parse_args())
    command = asked.pop("command")
    if command == "delete" and input("Type its address again to delete it: ") != asked["slug"]:
        print("The addresses differ. Nothing was deleted.")
        return 1
    try:
        print(asyncio.run(run(Settings(), command, asked.values())))
    except (Refused, FileNotFoundError, zipfile.BadZipFile) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
