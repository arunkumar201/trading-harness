"""What every request pays before its own work: login check, middleware, log line and metrics.

    uv run --all-packages python tests/load/overhead.py                 one copy of the API
    uv run --all-packages python tests/load/overhead.py --copies 2      two on one database

    uv run --all-packages python tests/load/overhead.py --orders 1000   an account with that many

It starts its own PostgreSQL, Redis and API, signs people in, and asks a few addresses from many
connections at once. ``cpu_ms`` is the processor time of the API for each answer, which other work
on the machine disturbs least. Needs what ``run.py`` needs, and stops everything again.

``--orders`` also fills the paper account, its events and the audit log of a busy server.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import itertools
import json
import secrets
import signal
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import httpx
from harness.market import SyntheticProvider
from harness.paper import OrderTicket, PaperAccount
from harness_api.audit import Audit
from harness_api.context import Caller, set_caller
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.paper import PaperService
from servers import Servers, free_port, start_stores
from sqlalchemy import text

ADDRESSES = {
    "no login": "/healthz",
    "login": "/api/v1/tools",
    "login and one read": "/api/v1/preferences/workspace",
    "session": "/api/v1/session",
}
OF_THE_ACCOUNT = {
    "account": "/api/v1/paper/account",
    "limits in use": "/api/v1/paper/risk",
    "performance": "/api/v1/paper/performance",
    "orders": "/api/v1/paper/orders",
    "audit log": "/api/v1/audit",
}
OTHERS_AUDIT_ROWS = 300_000
"""Newer than those of the account, so a page has to get past them."""


async def fill_up(url: str, orders: int) -> None:
    """A paper account with this many orders, and the rows that a busy server has beside it."""
    engine = create_engine(url.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        await migrate(engine)
        provider = SyntheticProvider()
        now = datetime.now(UTC)
        ticks = itertools.count()
        service = PaperService(
            create_sessions(engine),
            provider,
            Audit("load"),
            # A minute for each order, or the limit on orders a second refuses them.
            clock=lambda: now - timedelta(days=30) + timedelta(minutes=next(ticks) / 10),
        )
        set_caller(Caller())
        await service.recover()
        symbols = [listed.symbol for listed in provider.instruments()][:40]

        def trade(account: PaperAccount) -> None:
            for n in range(orders):
                side: Any = "BUY" if n % 3 else "SELL"
                symbol = symbols[n // 3 % len(symbols)]
                order = account.place_order(
                    OrderTicket(symbol=symbol, side=side, quantity=1, client_order_id=f"load-{n}")
                )
                if order.status == "OPEN":
                    account.cancel_order(order.id)

        await service.apply(trade, "load.fill")
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO domain_events (id, account_id, account_version, type, payload, "
                    "at, organisation_id) SELECT 'load-' || n, :account, 1, 'OrderAccepted', "
                    "'{}', now(), 'default' FROM generate_series(1, 100000) n"
                ),
                {"account": service.account_id},
            )
            await connection.execute(
                text(
                    "INSERT INTO audit_log (seq, at, actor, action, code_version, previous_hash, "
                    "hash, organisation_id) SELECT seq + n, now(), 'system', 'order.place', "
                    "'load', '', '', 'other' FROM audit_head, generate_series(1, :rows) n"
                ),
                {"rows": OTHERS_AUDIT_ROWS},
            )
            await connection.execute(
                text("UPDATE audit_head SET seq = seq + :rows"), {"rows": OTHERS_AUDIT_ROWS}
            )
        async with engine.execution_options(isolation_level="AUTOCOMMIT").connect() as connection:
            await connection.execute(text("ANALYZE"))
    finally:
        await engine.dispose()


async def ask(port: int, path: str, cookie: str, until: float, took: list[float]) -> None:
    """One connection that asks again as soon as it has its answer."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    head = f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: {cookie}\r\n\r\n".encode()
    try:
        while time.perf_counter() < until:
            began = time.perf_counter()
            writer.write(head)
            answer = await reader.readuntil(b"\r\n\r\n")
            if b" 200 " not in answer.split(b"\r\n", 1)[0]:
                raise RuntimeError(answer.decode(errors="replace"))
            fields = dict(
                line.lower().split(b": ", 1) for line in answer.split(b"\r\n")[1:] if b": " in line
            )
            await reader.readexactly(int(fields[b"content-length"]))
            took.append(time.perf_counter() - began)
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def load(
    ports: list[int], path: str, cookies: list[str], connections: int, seconds: float
) -> dict[str, float]:
    took: list[float] = []
    began = time.perf_counter()
    await asyncio.gather(
        *(
            ask(ports[n % len(ports)], path, cookies[n % len(cookies)], began + seconds, took)
            for n in range(connections)
        )
    )
    cut = statistics.quantiles(took, n=100)
    return {
        "answers": len(took),
        "per_second": round(len(took) / (time.perf_counter() - began)),
        "p50_ms": round(cut[49] * 1000, 2),
        "p95_ms": round(cut[94] * 1000, 2),
        "p99_ms": round(cut[98] * 1000, 2),
    }


def sign_in(port: int, password: str) -> str:
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=url, trust_env=False, timeout=30) as http:
        http.post(
            "/api/v1/session", json={"password": password}, headers={"Origin": url}
        ).raise_for_status()
        return "; ".join(f"{name}={value}" for name, value in http.cookies.items())


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--copies", type=int, default=1, help="of the API")
    parser.add_argument("--orders", type=int, default=0, help="in the paper account")
    parser.add_argument("--people", type=int, default=20)
    parser.add_argument("--connections", type=int, default=32)
    parser.add_argument("--seconds", type=float, default=6, help="for each address")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that what we started is stopped
    with tempfile.TemporaryDirectory(prefix="overhead-") as name:
        servers = Servers(Path(name))
        try:
            password = secrets.token_hex(12)
            env = start_stores(servers) | {
                "HARNESS_PASSWORD": password,
                "RESEARCH_IN_API": "false",
            }
            ports = [free_port() for _ in range(args.copies)]
            if args.orders:
                asyncio.run(fill_up(env["DATABASE_URL"], args.orders))
            for port in ports:
                command = [sys.executable, "-m", "harness_api", "--port", str(port)]
                servers.start(f"api-{port}", [*command, "--no-access-log"], **env)
            for port in ports:
                servers.wait(
                    f"api-{port}",
                    lambda url=f"http://127.0.0.1:{port}/readyz": (
                        httpx.get(url, timeout=5, trust_env=False).status_code == 200
                    ),
                )
            cookies = [sign_in(ports[0], password) for _ in range(args.people)]
            addresses = ADDRESSES | (OF_THE_ACCOUNT if args.orders else {})
            for what, path in addresses.items():
                asyncio.run(load(ports, path, cookies, args.connections, 1))  # to warm up
                before = servers.cpu_seconds("api-")
                found = asyncio.run(load(ports, path, cookies, args.connections, args.seconds))
                spent = (servers.cpu_seconds("api-") - before) * 1000 / found.pop("answers")
                shown = {"what": what, "path": path, **found, "cpu_ms": round(spent, 2)}
                print(json.dumps(shown), flush=True)
                servers.check()
        finally:
            servers.stop()


if __name__ == "__main__":
    main()
