"""One customer out into a file, away, and back, while the other customers don't change."""

# ruff: noqa: S608 - only our own table names go into the SQL here
from __future__ import annotations

import asyncio
import json
import zipfile
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from harness_api.audit import Audit, verify
from harness_api.customer_file import CustomerFile, Refused, customer_tables
from harness_api.db import create_engine, create_sessions, migrate
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from test_postgres import NOW, RECORDS, run_for

pytestmark = pytest.mark.integration

BOOKS = f"""
    INSERT INTO organisations (id, slug, name, created_at) VALUES ('ORG', 'ORG', 'Name', {NOW});
    INSERT INTO accounts (id, name, created_at, organisation_id)
        VALUES ('org-ORG-synthetic', 'Paper', {NOW}, 'ORG');
    INSERT INTO ledger_entries (id, account_id, sequence, kind, session, shares, at,
        organisation_id) VALUES ('l-ORG', 'org-ORG-synthetic', 1, 'OPENING', '2026-12-23', 0,
        {NOW}, 'ORG');
    INSERT INTO ledger_lines (entry_id, ledger_account, amount, organisation_id)
        VALUES ('l-ORG', 'cash', 10.0525, 'ORG');
"""


@pytest.fixture
async def engine(postgres_server: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(postgres_server)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await migrate(engine)
    for organisation in ("aaa", "bbb"):
        await run_for(organisation, engine, (BOOKS + RECORDS).replace("ORG", organisation))
    yield engine
    await engine.dispose()


@pytest.fixture
def customers(engine: AsyncEngine, tmp_path: Path) -> CustomerFile:
    return CustomerFile(
        create_sessions(engine), Audit("test"), tmp_path / "monitoring.db", timedelta(0)
    )


def _number(table: str) -> str:
    """The column whose value is new after a restore."""
    return "id" if table == "research_events" else "seq"


async def rows(engine: AsyncEngine, organisation: str) -> dict[str, list[str]]:
    """Everything of one customer but the activity log, waiting jobs and number of a message."""
    return {
        table.name: [
            await run_for(
                organisation,
                engine,
                f"SELECT coalesce(json_agg(to_jsonb(t) - '{_number(table.name)}' "
                "ORDER BY t::text)::text, '') "
                f"FROM {table.name} t WHERE organisation_id = '{organisation}'",
            )
        ]
        for table in customer_tables()
        if table.name not in {"audit_log", "jobs"}
    }


async def close(engine: AsyncEngine, slug: str) -> None:
    await run_for(slug, engine, f"UPDATE organisations SET closed_at = {NOW} WHERE slug = '{slug}'")


async def test_out_away_and_back(
    engine: AsyncEngine, customers: CustomerFile, tmp_path: Path
) -> None:
    before = {name: await rows(engine, name) for name in ("aaa", "bbb")}
    await run_for("bbb", engine, "UPDATE organisations SET home_market = 'BSE' WHERE slug = 'bbb'")
    file = tmp_path / "bbb.zip"
    counts = await customers.export("bbb", file)
    assert counts["ledger_lines"] == counts["messages"] == counts["research_runs"] == 1
    assert counts["company_paper"] == counts["trader_accounts"] == 1
    assert file.stat().st_mode & 0o077 == 0
    await close(engine, "bbb")

    await customers.delete("bbb")
    assert await rows(engine, "aaa") == before["aaa"]
    assert not any(each[0] for each in (await rows(engine, "bbb")).values())
    with pytest.raises(Exception, match=r"append-only|may not|cannot"):  # nobody else may
        await run_for("aaa", engine, "DELETE FROM ledger_lines")

    assert await customers.restore(file) == "bbb"
    assert {name: await rows(engine, name) for name in ("aaa", "bbb")} == before
    suspended = "SELECT suspended_at IS NOT NULL FROM organisations WHERE slug = 'bbb'"
    assert await run_for("bbb", engine, suspended)
    market = "SELECT home_market FROM organisations WHERE slug = 'bbb'"
    assert await run_for("bbb", engine, market) == "BSE"
    assert (await verify(create_sessions(engine))).ok
    with pytest.raises(Refused, match="already"):
        await customers.restore(file)


async def test_a_file_from_the_version_before_the_company_settings(
    engine: AsyncEngine, customers: CustomerFile, tmp_path: Path
) -> None:
    """That version runs next to the new one during an update, on the database of the new one."""
    new, old = tmp_path / "new.zip", tmp_path / "old.zip"
    await customers.export("bbb", new)
    await close(engine, "bbb")
    await customers.delete("bbb")
    four = ("country", "home_market", "currency", "time_zone")

    def make_older() -> None:
        with zipfile.ZipFile(new) as source, zipfile.ZipFile(old, "w") as target:
            for name in source.namelist():
                content = source.read(name)
                if name == "about.json":
                    about = json.loads(content)
                    for setting in four:
                        del about["organisation"][setting]
                    content = json.dumps(about).encode()
                target.writestr(name, content)

    await asyncio.to_thread(make_older)
    assert await customers.restore(old) == "bbb"
    settings = f"SELECT concat_ws(' ', {', '.join(four)}) FROM organisations WHERE slug = 'bbb'"
    assert await run_for("bbb", engine, settings) == "IN NSE INR Asia/Kolkata"


async def test_only_a_closed_one_goes_and_only_after_a_while(
    engine: AsyncEngine, customers: CustomerFile, tmp_path: Path
) -> None:
    with pytest.raises(Refused, match="Close it first"):
        await customers.delete("bbb")
    with pytest.raises(Refused, match="first organisation"):
        await customers.delete("default")
    await run_for("bbb", engine, "UPDATE organisations SET closed_at = now() WHERE slug = 'bbb'")
    patient = CustomerFile(create_sessions(engine), Audit("test"), tmp_path / "monitoring.db")
    with pytest.raises(Refused, match="90 days"):
        await patient.delete("bbb")
    # These statements run as a superuser, whom row security doesn't hold back.
    people = "SELECT count(*) FROM users WHERE organisation_id = 'bbb'"
    assert await run_for("bbb", engine, people) == 1


async def test_a_file_with_a_row_of_another_customer_is_refused_whole(
    engine: AsyncEngine, customers: CustomerFile, tmp_path: Path
) -> None:
    good, bad = tmp_path / "good.zip", tmp_path / "bad.zip"
    await customers.export("bbb", good)
    await close(engine, "bbb")
    await customers.delete("bbb")

    def spoil() -> None:
        with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
            for name in source.namelist():
                content = source.read(name)
                if name == "tables/messages.jsonl":
                    row = json.loads(content) | {"organisation_id": "aaa"}
                    content = json.dumps(row).encode()
                target.writestr(name, content)

    await asyncio.to_thread(spoil)
    before = await rows(engine, "aaa")
    with pytest.raises(Refused, match="another customer"):
        await customers.restore(bad)
    assert await rows(engine, "aaa") == before
    count = "SELECT count(*) FROM organisations WHERE slug = 'bbb'"
    assert await run_for("bbb", engine, count) == 0
