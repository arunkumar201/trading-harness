"""Logs in to a broker with your own keys, reads the account and says how long each step took.

It never places anything, and never prints a key. Put the keys in the environment, named as the
connector names them, in capitals:

    BROKER=alpaca-paper API_KEY=... API_SECRET=... \\
        uv run --all-packages python scripts/broker-check.py

A broker with a login page also needs CODE, which that page sends back. A real account is refused
unless you add --real-read.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from collections.abc import Awaitable

from harness.brokers import Broker, real_connectors
from harness.brokers.wire import new_client
from harness.tools import ToolError


async def _timed[T](step: str, work: Awaitable[T]) -> T:
    start = time.perf_counter()
    result = await work
    print(f"{step}: {(time.perf_counter() - start) * 1000:.0f} ms")
    return result


async def _check(broker: Broker, code: str, keys: dict[str, str]) -> None:
    session = await _timed("Log in", broker.exchange(code, keys))
    token = session.token.get_secret_value()
    try:
        portfolio = await _timed("Read portfolio", broker.portfolio(token))
    finally:
        await _timed("Log out", broker.logout(token))
    print(
        f"Holdings: {len(portfolio.holdings)}, open positions: {len(portfolio.positions)}, "
        f"cash balances: {len(portfolio.cash)}"
    )


async def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--real-read", action="store_true", help="allow reading a real account")
    real_read = parser.parse_args(arguments).real_read
    async with new_client() as client:
        brokers = {broker.id: broker for broker in real_connectors(client)[0]}
        broker = brokers.get(os.environ.get("BROKER", ""))
        if broker is None:
            sys.exit(f"Error: set BROKER to one of: {', '.join(brokers)}")
        if not broker.demo and not real_read:
            sys.exit(f"Error: {broker.id} is a real account. Add --real-read to read it.")
        keys = {field.name: os.environ.get(field.name.upper(), "") for field in broker.keys}
        if missing := [name.upper() for name, value in keys.items() if not value]:
            sys.exit(f"Error: set {', '.join(missing)}")
        code = os.environ.get("CODE", "")
        if not code and broker.login_url("check", keys) is not None:
            sys.exit(f"Error: log in on the page of {broker.title} and set CODE to what it gives")
        try:
            await _check(broker, code, keys)
        except ToolError as error:
            message = str(error)
            for value in (*keys.values(), code):
                message = message.replace(value, "***") if value else message
            sys.exit(f"Error: {message}")
        except Exception as error:
            # Only its kind: the message may quote what was sent.
            sys.exit(f"Error: {type(error).__name__} in the connector")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
