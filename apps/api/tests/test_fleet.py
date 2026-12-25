"""``core`` with the accounts of two organisations. Needs PostgreSQL, as ``core`` does."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import PROVIDER
from harness.paper import OrderTicket
from harness.testing import SessionClock
from harness_api.audit import Audit
from harness_api.context import FIRST_ORGANISATION, Caller, Role, acting_as
from harness_api.core import fleet as fleet_module
from harness_api.core.commands import CoreClient, PlaceOrder, SetTradingState
from harness_api.core.company import Company
from harness_api.core.fleet import Fleet
from harness_api.core.halt import ask, main, write_file
from harness_api.core.lease import Lease
from harness_api.core.service import Core, create_app
from harness_api.db import OrganisationRow, create_engine, create_sessions, migrate
from harness_api.http import ApiError
from harness_api.paper import Books, PaperService
from harness_api.trader_accounts import AccountKey, TraderAccounts
from sqlalchemy import insert, text, update

pytestmark = pytest.mark.integration

SECRET = "test-only-" + "x" * 32
BETA = "b" * 32
GAMMA = "c" * 32
# Just after the last close of the sample prices. By today's date they would be too old to trade on.
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def person(organisation: str) -> Caller:
    return Caller("session", role=Role.ADMIN, fresh=True, organisation_id=organisation)


class Setup:
    def __init__(self, fleet: Fleet, client: CoreClient, sessions: Any, folder: Path) -> None:
        self.fleet, self.client, self.sessions, self.folder = fleet, client, sessions, folder

    def shared(self, organisation: str) -> Core | None:
        return self.fleet.find(AccountKey(organisation))

    async def order(self, organisation: str) -> dict[str, Any]:
        key = f"{organisation}-{asyncio.get_running_loop().time()}"
        ticket = OrderTicket(symbol="ZELQORA", side="BUY", quantity=1, client_order_id=key)
        with acting_as(person(organisation)):
            placed: dict[str, Any] = await self.client.send(PlaceOrder(ticket=ticket), key)
        return placed

    async def state(self, organisation: str) -> str:
        core = self.shared(organisation)
        assert core is not None
        with acting_as(person(organisation)):
            return (await core.paper.look())[0]

    async def set_state(self, organisation: str, state: Any) -> None:
        with acting_as(person(organisation)):
            await self.client.send(SetTradingState(state=state, reason="A test"))

    async def suspend(self, at: datetime | None) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                update(OrganisationRow).where(OrganisationRow.id == BETA).values(suspended_at=at)
            )


async def until(true: Callable[[], bool]) -> None:
    async with asyncio.timeout(20):
        while not true():  # noqa: ASYNC110 - what we wait for sets no event
            await asyncio.sleep(0.05)


@asynccontextmanager
async def running(url: str, folder: Path) -> AsyncIterator[Setup]:
    engine = create_engine(url)
    await migrate(engine)
    sessions = create_sessions(engine)
    async with sessions.begin() as session:
        await session.execute(
            insert(OrganisationRow).values(
                id=BETA, slug="beta", name="Beta", created_at=datetime.now(UTC)
            )
        )

    def open_account(key: AccountKey) -> Core:
        paper = PaperService(
            sessions,
            PROVIDER,
            audit,
            clock=SessionClock(PROVIDER),  # by the real one, its prices are too old for an order
            **key._asdict(),
        )
        lease = Lease(sessions, paper.account_id, "test")
        return Core(paper, lease, folder, listens=key == AccountKey(FIRST_ORGANISATION))

    audit = Audit("test")
    first, stop = open_account(AccountKey(FIRST_ORGANISATION)), asyncio.Event()
    fleet = Fleet(
        first, open_account, TraderAccounts(sessions), Company(sessions, audit), look_every=0.05
    )
    app = create_app(first, SECRET, fleet.submit)
    client = CoreClient("http://core", SECRET, transport=httpx.ASGITransport(app=app))
    task = asyncio.create_task(fleet.run(stop))
    try:
        await until(lambda: (beta := fleet.find(AccountKey(BETA))) is not None and beta.ready())
        yield Setup(fleet, client, sessions, folder)
    finally:
        stop.set()
        await task
        await client.close()
        await engine.dispose()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "run"


@pytest.fixture
def url(empty_postgres: str) -> str:
    return empty_postgres


async def test_two_organisations_trade_at_once(url: str, folder: Path) -> None:
    async with running(url, folder) as core:
        orders = await asyncio.gather(*(core.order(o) for o in (FIRST_ORGANISATION, BETA) * 3))
        assert len({order["id"] for order in orders}) == 6
        assert {order["status"] for order in orders} == {"OPEN"}
        for organisation in (FIRST_ORGANISATION, BETA):
            one = core.shared(organisation)
            assert one is not None
            with acting_as(person(organisation)):
                assert len((await one.paper.snapshot()).orders) == 3
                assert (await one.recovery.check()).ok


async def test_a_persons_stop_leaves_the_others_trading(url: str, folder: Path) -> None:
    async with running(url, folder) as core:
        await core.set_state(BETA, "HALTED")
        assert await core.state(FIRST_ORGANISATION) == "ACTIVE"
        assert (await core.order(BETA))["status"] == "REJECTED"
        assert (await core.order(FIRST_ORGANISATION))["status"] != "REJECTED"


async def test_the_stop_on_the_server_stops_everyone(url: str, folder: Path) -> None:
    async with running(url, folder) as core:
        assert await asyncio.to_thread(ask, folder, "All of it")
        assert [await core.state(o) for o in (FIRST_ORGANISATION, BETA)] == ["HALTED"] * 2
        for organisation in (FIRST_ORGANISATION, BETA):
            await core.set_state(organisation, "ACTIVE")
        write_file(folder, "All of it again")
        async with asyncio.timeout(10):
            while [  # noqa: ASYNC110 - the file is looked at on a timer
                await core.state(o) for o in (FIRST_ORGANISATION, BETA)
            ] != ["HALTED"] * 2:
                await asyncio.sleep(0.1)
        with pytest.raises(ApiError):  # the file is still there
            await core.set_state(BETA, "ACTIVE")


async def test_the_stop_holds_for_an_account_that_waits_to_be_tried_again(
    url: str, folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fleet_module, "_TRY_AGAIN_SECONDS", 2.0)
    monkeypatch.setenv("CORE_RUN_DIR", str(folder))
    async with running(url, folder) as core:
        async with core.sessions.begin() as session:  # what a missed renewal does
            await session.execute(
                text(
                    "UPDATE account_leases SET fencing_token = fencing_token + 1,"
                    " expires_at = clock_timestamp() WHERE account_id LIKE 'org-%'"
                )
            )
        with pytest.raises(ApiError):
            await core.order(BETA)
        await until(lambda: core.shared(BETA) is None)
        assert await asyncio.to_thread(main, ["Stop everything"]) == 3
        assert "Halted." not in capsys.readouterr().out
        assert (folder / "HALT").exists()
        assert await core.state(FIRST_ORGANISATION) == "HALTED"
        await until(lambda: (beta := core.shared(BETA)) is not None and beta.ready())
        assert await core.state(BETA) == "HALTED"
        assert (await core.order(BETA))["status"] == "REJECTED"


async def test_the_stop_holds_for_an_account_that_opens_later(url: str, folder: Path) -> None:
    async with running(url, folder) as core:

        async def reopen() -> None:
            await core.suspend(datetime.now(UTC))
            await until(lambda: core.shared(BETA) is None)
            await core.suspend(None)
            await until(lambda: (beta := core.shared(BETA)) is not None and beta.ready())

        await core.suspend(datetime.now(UTC))
        await until(lambda: core.shared(BETA) is None)
        assert await asyncio.to_thread(ask, folder, "All of it")  # nobody else may trade now
        await core.suspend(None)
        await until(lambda: (beta := core.shared(BETA)) is not None and beta.ready())
        assert await core.state(BETA) == "HALTED"

        await core.set_state(BETA, "ACTIVE")  # a person decided, so a restart changes nothing
        await reopen()
        assert await core.state(BETA) == "ACTIVE"

        assert await asyncio.to_thread(ask, folder, "Once more")
        await core.set_state(BETA, "ACTIVE")
        await core.set_state(FIRST_ORGANISATION, "ACTIVE")
        await core.set_state(FIRST_ORGANISATION, "HALTED")  # this one account, from the app
        async with core.sessions.begin() as session:
            await session.execute(
                insert(OrganisationRow).values(
                    id=GAMMA, slug="gamma", name="Gamma", created_at=datetime.now(UTC)
                )
            )
        await until(lambda: (gamma := core.shared(GAMMA)) is not None and gamma.ready())
        assert await core.state(GAMMA) == "ACTIVE"


async def test_the_readiness_answer_counts_the_others(url: str, folder: Path) -> None:
    async with running(url, folder) as core:
        await until(lambda: core.fleet.not_ready() == 0 and bool(core.fleet._wanted))
        beta = core.shared(BETA)
        assert beta is not None
        beta.paper.books = Books("differences", "They differ.", ("one",))
        assert core.fleet.not_ready() == 1
        assert core.fleet.first.ready()  # so nothing restarts the process for it
        await core.suspend(datetime.now(UTC))
        await until(lambda: core.fleet.not_ready() == 0)


async def test_a_suspended_organisation_takes_no_orders(url: str, folder: Path) -> None:
    async with running(url, folder) as core:
        await core.suspend(datetime.now(UTC))
        await until(lambda: core.shared(BETA) is None)
        with pytest.raises(ApiError) as refused:
            await core.order(BETA)
        assert refused.value.code == "not_writer"
        assert (await core.order(FIRST_ORGANISATION))["status"] != "REJECTED"
        await core.suspend(None)
        await until(lambda: (beta := core.shared(BETA)) is not None and beta.ready())
        assert (await core.order(BETA))["status"] != "REJECTED"
