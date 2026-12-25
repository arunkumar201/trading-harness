"""Times one paper order in an account that already holds many finished ones.

    uv run --all-packages python tests/load/orders.py               none, and the 1,000 it keeps
    uv run --all-packages python tests/load/orders.py --old 0 500

It starts a PostgreSQL of its own and deletes it again. It runs what ``core`` runs for each order,
without HTTP and with nothing else going on.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from harness.market import SyntheticProvider
from harness.paper import OrderTicket, PaperAccount
from harness_api.audit import Audit
from harness_api.context import Caller, set_caller
from harness_api.core.repository import Repository
from harness_api.db import create_engine, create_sessions, downgrade, migrate
from harness_api.paper import PaperService
from servers import Servers, start_postgres

ORDERS = 100
WARM_UP = 10


def ticket(symbol: str, key: str) -> OrderTicket:
    return OrderTicket(symbol=symbol, side="BUY", quantity=1, client_order_id=key)


async def fill_up(service: PaperService, symbol: str, old: int) -> None:
    """Orders that are over: refused by the limit on orders a second, or cancelled."""

    def place(account: PaperAccount) -> None:
        for n in range(old):
            order = account.place_order(ticket(symbol, f"old-{n}"))
            if order.status == "OPEN":
                account.cancel_order(order.id)

    if old:
        await service.apply(place, "load.fill")


async def measure(url: str, old: int) -> str:
    engine = create_engine(url)
    try:
        await downgrade(engine)
        await migrate(engine)
        provider = SyntheticProvider()
        service = PaperService(create_sessions(engine), provider, Audit("load"))
        service.repository = Repository(service.account_id)
        set_caller(Caller())
        await service.recover()
        symbol = provider.instruments()[0].symbol
        await fill_up(service, symbol, old)
        rules: list[float] = []
        work = service._work

        def timed(*args: Any) -> Any:
            began = time.perf_counter()
            done = work(*args)
            rules.append(time.perf_counter() - began)
            return done

        service._work = timed  # type: ignore[method-assign]
        whole = []
        for n in range(WARM_UP + ORDERS):
            began = time.perf_counter()
            order = await service.place(ticket(symbol, f"new-{n}"))
            whole.append(time.perf_counter() - began)
            if order.status == "OPEN":
                await service.cancel(order.id)
        return f"{old:5} old orders: {spread(whole)}   of it rules and account {spread(rules)}"
    finally:
        await engine.dispose()


def spread(times: list[float]) -> str:
    ordered = sorted(times[WARM_UP:])
    p50, p95 = (ordered[int(len(ordered) * part)] * 1000 for part in (0.5, 0.95))
    return f"p50 {p50:5.1f}  p95 {p95:5.1f} ms"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--old", type=int, nargs="+", default=[0, 1000])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="load-") as name:
        servers = Servers(Path(name))
        try:
            port = start_postgres(servers)
            for old in args.old:
                url = f"postgresql+asyncpg://load@127.0.0.1:{port}/postgres"
                print(asyncio.run(measure(url, old)), flush=True)
        finally:
            servers.stop()


if __name__ == "__main__":
    main()
