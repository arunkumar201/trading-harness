"""A company whose traders may each have a paper account, with and without ``core``."""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from api_support import PROVIDER, Client, Connect, client_for, until
from harness.testing import SessionClock
from harness_api.audit import Audit
from harness_api.context import FIRST_ORGANISATION, Role
from harness_api.core.company import Company
from harness_api.core.fleet import Fleet
from harness_api.core.lease import Lease
from harness_api.core.service import Core, create_app
from harness_api.db import create_engine, create_sessions
from harness_api.paper import PaperService
from harness_api.trader_accounts import AccountKey, TraderAccounts

PASSWORD = "correct horse battery"
SECRET = "test-only-" + "x" * 32
OWN = {"Origin": "http://localhost"}
SETTINGS: dict[str, Any] = {
    "harness_password": PASSWORD,
    "research_in_api": False,
    "login_attempts_per_client": 100,
}
SHARED = AccountKey(FIRST_ORGANISATION)

PAPER = "/api/v1/paper"
CHOICE = "/api/v1/company-settings/paper-accounts"
OWN_ACCOUNTS = {"own_accounts": True, "max_at_stake": "10000000", "max_day_loss": "300000"}
STOCK = "ZELQORA"


class FleetProcess(httpx.AsyncBaseTransport):
    """``core`` for all accounts, in this process and with the database rights of ``core``."""

    def __init__(self, url: str, folder: Path, refresh_every: float = 0.2) -> None:
        self._engine = create_engine(url)
        self.sessions = create_sessions(self._engine)
        self.folder = folder
        self._stop = asyncio.Event()
        audit = Audit("core")
        gates: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

        def open_account(key: AccountKey) -> Core:
            clock = SessionClock(PROVIDER)
            options = {**key._asdict(), "gate": gates[key.organisation]}
            paper = PaperService(self.sessions, PROVIDER, audit, clock=clock, **options)
            lease = Lease(self.sessions, paper.account_id, "test")
            return Core(paper, lease, folder, refresh_every=refresh_every, listens=key == SHARED)

        first = open_account(SHARED)
        known, company = TraderAccounts(self.sessions), Company(self.sessions, audit)
        self.fleet = Fleet(first, open_account, known, company, look_every=0.05)
        self._http = httpx.ASGITransport(create_app(first, SECRET, self.fleet.submit))
        self._running: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._running = asyncio.create_task(self.fleet.run(self._stop))
        await until(self._first_ready)

    async def _first_ready(self) -> bool:
        return self.fleet.first.ready()

    async def ready(self, accounts: int, within: float = 20) -> None:
        """Until that many accounts take orders."""

        async def they_are() -> bool:
            running = [r.core for r in self.fleet._others.values()]
            return sum(core.ready() for core in [self.fleet.first, *running]) == accounts

        await until(they_are, within)

    async def stop(self) -> None:
        self._stop.set()
        if self._running is not None:
            await self._running
        self._running = None
        await self._engine.dispose()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._running is None:
            raise httpx.ConnectError("refused", request=request)
        return await self._http.handle_async_request(request)


@dataclass
class Desk:
    """A company at work: its admin, two traders and a viewer, each signed in."""

    client: Client
    """Nobody is signed in on this one."""
    core: FleetProcess | None
    people: dict[str, Client]

    def __getitem__(self, name: str) -> Client:
        return self.people[name]

    async def add(self, name: str, role: Role) -> Client:
        """A new colleague."""
        await self.client.services.logins.users.add(name, role, PASSWORD)
        self.people[name] = await sign_in(self.client, name)
        await self.settled()
        return self.people[name]

    async def give_own_accounts(self, **limits: str) -> None:
        reply = await self["asha"].post(CHOICE, json=OWN_ACCOUNTS | limits)
        assert reply.status_code == 200, reply.text
        await self.settled()

    async def settled(self) -> None:
        """Until ``core`` runs just the accounts that there are."""
        if self.core is not None:
            await self.core.ready(len(await self.client.services.papers.known.running()))

    async def key(self, name: str) -> AccountKey:
        """Of this person, from the rows."""
        user = await self.client.services.logins.users.find(name)
        assert user is not None
        keys = await self.client.services.papers.known.running()
        return next(key for key in keys if key.owner == user.id)

    async def account_id(self, name: str) -> str:
        return self.client.services.papers.open(await self.key(name)).account_id


async def sign_in(client: Client, name: str | None) -> Client:
    one = client_for(client)
    one.headers.update(OWN)
    body = {"password": PASSWORD} | ({"name": name} if name else {})
    reply = await one.post("/api/v1/session", json=body)
    assert reply.status_code == 204, reply.text
    return one


@asynccontextmanager
async def desk(
    connect: Connect, core: Callable[[], FleetProcess] | None = None, **settings: Any
) -> AsyncIterator[Desk]:
    process = None
    if core is not None:
        process = core()
        await process.start()
        settings |= {"core": process, "core_url": "http://core.test", "core_secret": SECRET}
    try:
        async with connect(**SETTINGS | settings) as client:
            users = client.services.logins.users
            if not await users.all():
                await users.add("asha", Role.ADMIN, PASSWORD)
                await users.add("ravi", Role.TRADER, PASSWORD)
                await users.add("mira", Role.TRADER, PASSWORD)
                await users.add("vik", Role.VIEWER, PASSWORD)
            people = {name: await sign_in(client, name) for name in ("asha", "ravi", "mira", "vik")}
            yield Desk(client, process, people)
    finally:
        with contextlib.suppress(Exception):
            if process is not None:
                await process.stop()


async def buy(client: Client, quantity: int = 1, symbol: str = STOCK) -> dict[str, Any]:
    body = {"symbol": symbol, "side": "BUY", "quantity": quantity}
    reply = await client.post(f"{PAPER}/orders", json=body)
    assert reply.status_code == 200, reply.text
    order: dict[str, Any] = reply.json()
    return order


async def account(client: Client) -> dict[str, Any]:
    reply = await client.get(f"{PAPER}/account")
    assert reply.status_code == 200, reply.text
    shown: dict[str, Any] = reply.json()
    return shown
