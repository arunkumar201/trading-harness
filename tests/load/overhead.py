"""What every request pays before its own work: login check, middleware, log line and metrics.

    uv run --all-packages python tests/load/overhead.py                 one copy of the API
    uv run --all-packages python tests/load/overhead.py --copies 2      two on one database

It starts its own PostgreSQL, Redis and API, signs people in, and asks four addresses from many
connections at once. Needs what ``run.py`` needs, and stops everything again.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import secrets
import signal
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import httpx
from servers import Servers, free_port, start_stores

ADDRESSES = {
    "no login": "/healthz",
    "login": "/api/v1/tools",
    "login and one read": "/api/v1/preferences/workspace",
    "session": "/api/v1/session",
}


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
            for what, path in ADDRESSES.items():
                asyncio.run(load(ports, path, cookies, args.connections, 1))  # to warm up
                found = asyncio.run(load(ports, path, cookies, args.connections, args.seconds))
                print(json.dumps({"what": what, "path": path, **found}), flush=True)
                servers.check()
        finally:
            servers.stop()


if __name__ == "__main__":
    main()
