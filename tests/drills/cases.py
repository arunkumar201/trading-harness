"""One function per failure: break it, check what the app does, mend it, check again."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import httpx
from stack import Stack, check, wait_for

# --- what every case uses -------------------------------------------------------------------------


def symbol(stack: Stack) -> str:
    return str(stack.get("/api/v1/market/instruments")["instruments"][0]["symbol"])


def order(client: httpx.Client, stock: str, key: str | None = None) -> httpx.Response | None:
    """Buy one share. None when no answer came back."""
    ticket = {"symbol": stock, "side": "BUY", "quantity": 1, "client_order_id": key or new_key()}
    try:
        return client.post("/api/v1/paper/orders", json=ticket)
    except httpx.HTTPError:
        return None


def new_key() -> str:
    return f"drill-{uuid.uuid4().hex}"


def placed(client: httpx.Client, stock: str) -> str:
    response = order(client, stock)
    check(response is not None and response.status_code == 200, f"an order failed: {response!r}")
    assert response is not None
    check(response.json()["status"] != "REJECTED", f"an order was rejected: {response.json()}")
    return str(response.json()["id"])


def refused(client: httpx.Client, stock: str) -> int:
    response = order(client, stock)
    check(response is not None, "an order got no answer at all")
    assert response is not None
    check(response.status_code >= 500, f"an order was not refused: {response.text}")
    return response.status_code


def account_is_right(stack: Stack, acknowledged: list[str]) -> None:
    """Every order the app said it saved is there once, and the books agree."""
    ready = stack.get("/readyz")
    check(ready["checks"]["books"] == "ok", f"the books don't agree: {ready}")
    account = stack.get("/api/v1/paper/account")
    ids = [o["id"] for o in account["orders"]]
    check(len(ids) == len(set(ids)), "an order is in the account twice")
    lost = set(acknowledged) - set(ids)
    check(not lost, f"{len(lost)} of {len(acknowledged)} saved orders are gone")
    check(account["cash"] == account["starting_cash"], "cash moved though no order has filled")
    check(not account["positions"], "there is a position though no order has filled")


def live(stack: Stack, seconds: float = 4) -> list[dict[str, Any]]:
    """What the live analysis stream says for a few seconds: a snapshot, then changes."""
    updates: list[dict[str, Any]] = []
    deadline = time.monotonic() + seconds
    timeout = httpx.Timeout(10, read=seconds)
    try:
        with stack.http.stream("GET", "/api/v1/analysis/stream", timeout=timeout) as response:
            check(response.status_code == 200, f"the price stream answered {response.status_code}")
            for line in response.iter_lines():
                if line.startswith("data: "):
                    updates.append(json.loads(line[6:]))
                if time.monotonic() > deadline:
                    break
    except httpx.ReadTimeout:
        pass
    return updates


def prices_move(stack: Stack) -> None:
    changes = live(stack)[1:]
    check(any(u["analyses"] for u in changes), "prices have stopped moving")


def trading_state(stack: Stack) -> str:
    return str(stack.get("/api/v1/services")["trading"]["state"])


# --- the failures ---------------------------------------------------------------------------------


def core_killed(stack: Stack) -> str:
    stack.up("api", "prometheus")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]

    def keep_sending() -> str:
        """Orders, one after another, until one gets no answer. Returns that one's key."""
        while True:
            key = new_key()
            answer = order(stack.http, stock, key)
            if answer is None:
                return key
            if answer.status_code == 200:
                saved.append(answer.json()["id"])
            # The account shows its newest 100 finished orders, so don't make more than that.
            time.sleep(0.2)

    with ThreadPoolExecutor(4) as pool:
        sending = [pool.submit(keep_sending) for _ in range(4)]
        wait_for("orders are flowing", lambda: len(saved) > 8)
        stack.compose("kill", "--signal", "KILL", "api")
        unanswered = [f.result() for f in sending]
    check(order(stack.http, stock) is None, "something still answers for the killed process")
    stack.alert_fires("ServiceDown")

    stack.up("api")
    # A client that got no answer sends the same order again. It must not be placed twice.
    for key in unanswered:
        again = [order(stack.http, stock, key) for _ in range(2)]
        ids = {a.json()["id"] for a in again if a is not None and a.status_code == 200}
        check(len(ids) == 1, f"the same order sent twice gave {len(ids)} orders")
        saved.extend(ids)
    time.sleep(1.1)  # past the limit on orders a second
    saved.append(placed(stack.http, stock))
    account_is_right(stack, saved)
    prices_move(stack)
    return "no saved order lost or doubled, ServiceDown raised"


def two_core(stack: Stack) -> str:
    stack.up("api")
    second = stack.run_second_api()
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    with ThreadPoolExecutor(8) as pool:
        for _ in range(3):
            clients = [stack.http, second] * 6
            answers = list(pool.map(lambda client: order(client, stock), clients))
            for answer in answers:
                check(answer is not None, "an order got no answer")
                assert answer is not None
                busy = answer.status_code == 503  # nothing saved, and the caller is told so
                check(busy or answer.status_code == 200, f"an order failed: {answer.text}")
                if not busy:
                    saved.append(answer.json()["id"])
            time.sleep(1.1)  # past the limit on orders a second
        check(len(saved) > 20, f"only {len(saved)} orders were saved, too few to prove anything")
        account_is_right(stack, saved)
    return f"{len(saved)} orders from two writers, none lost or doubled"


def redis_lost(stack: Stack) -> str:
    stack.up("api", "prometheus", "redis-exporter")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    stack.compose("stop", "redis")

    saved.append(placed(stack.http, stock))
    prices_move(stack)
    check(stack.get("/readyz")["checks"]["redis"] == "down", "readyz doesn't say Redis is down")
    stack.alert_fires("RedisDown")

    stack.compose("start", "redis")
    unsent = "SELECT count(*) FROM outbox WHERE published_at IS NULL"
    wait_for("the events that waited are sent", lambda: int(stack.sql(unsent)) == 0, 90)
    account_is_right(stack, saved)
    return "orders saved, waiting events sent later, RedisDown raised"


def postgres_lost(stack: Stack) -> str:
    stack.up("api", "prometheus", "postgres-exporter")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    stack.compose("stop", "postgres")

    status = refused(stack.http, stock)
    check(trading_state(stack) == "HALTED", "trading is not HALTED without a database")
    prices_move(stack)
    stack.alert_fires("PostgresDown")

    stack.compose("start", "postgres")
    wait_for("the database is back", lambda: stack.http.get("/readyz").is_success)
    account_is_right(stack, saved)
    count = len(stack.get("/api/v1/paper/account")["orders"])
    check(count == len(saved), "the order that was refused is in the account after all")
    saved.append(placed(stack.http, stock))
    account_is_right(stack, saved)
    return f"orders refused ({status}) and HALTED, prices moved, PostgresDown raised"


def feed_stopped(stack: Stack) -> str:
    stack.up("api")
    stock = symbol(stack)
    prices_move(stack)
    stack.execute("api", "touch", "/tmp/feed-stopped")  # noqa: S108

    def all_stale() -> bool:
        analyses = live(stack, 1)[0]["analyses"]
        return bool(analyses) and all(a["status"] == "stale" for a in analyses)

    wait_for("every price is marked stale", all_stale, 45)
    check(not any(u["analyses"] for u in live(stack)[1:]), "prices still move without a feed")
    saved = [placed(stack.http, stock)]  # waits for a later close, never fills on the old price
    account_is_right(stack, saved)

    stack.execute("api", "rm", "/tmp/feed-stopped")  # noqa: S108
    wait_for("prices move again", lambda: any(u["analyses"] for u in live(stack, 2)[1:]))
    return "prices marked stale, no fill on an old price (no alert on main)"


def ai_slow_or_over_budget(stack: Stack) -> str:
    stack.up("api")
    stock = symbol(stack)
    answer: list[str] = []

    def ask() -> None:
        body = {"message": "How is the market?"}
        answer.append(stack.http.post("/api/v1/chat", json=body).text)

    asking = threading.Thread(target=ask)
    began = time.monotonic()
    asking.start()
    time.sleep(1)
    saved = [placed(stack.http, stock)]
    prices_move(stack)
    asking.join()
    waited = time.monotonic() - began
    check("event: error" in answer[0], "a chat turn with a hung model did not end in an error")
    check("took longer than" in answer[0], f"the error doesn't say why: {answer[0][-300:]}")
    check(waited < 20, f"the chat turn took {waited:.0f}s to give up")

    # Research with a model that answers, and says each reply used far more than the budget.
    run_id = start_research(stack, stock)
    wait_for("the research run ends", lambda: research(stack, run_id)["status"] in ENDED, 90)
    report = research(stack, run_id)
    # The first replies spent the budget, so the reviewer must never have been asked.
    notes = {claim["note"] for claim in report.get("claims", [])}
    check(notes == {"Not reviewed."}, f"the model was asked again past its budget: {report}")
    account_is_right(stack, saved)
    return "chat gave up in time, research stopped at its token budget (no alert on main)"


ENDED = ("done", "failed", "cancelled")


def start_research(stack: Stack, stock: str) -> str:
    body = {"arguments": {"symbol": stock}}
    response = stack.http.post("/api/v1/tools/start_research", json=body)
    response.raise_for_status()
    return str(response.json()["data"]["run_id"])


def research(stack: Stack, run_id: str) -> dict[str, Any]:
    body = {"arguments": {"run_id": run_id}}
    response = stack.http.post("/api/v1/tools/get_research_report", json=body)
    response.raise_for_status()
    data: dict[str, Any] = response.json()["data"]
    return data


def worldmonitor_down(stack: Stack) -> str:
    stack.up("api")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    meta = stack.get("/api/v1/intelligence/events")["meta"]
    check(meta["health"] != "ok", f"WorldMonitor is gone but its health is ok: {meta}")
    check(not stack.get("/api/v1/intelligence/events")["events"], "events came from nowhere")
    prices_move(stack)
    account_is_right(stack, saved)
    return f"health {meta['health']}, orders and prices unaffected (no alert on main)"


def worker_killed(stack: Stack) -> str:
    stack.compose("--profile", "worker", "up", "--detach", "--wait", "api", "worker")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    run_id = start_research(stack, stock)
    wait_for("the worker takes the job", lambda: research(stack, run_id)["status"] == "running")
    time.sleep(1)
    stack.compose("--profile", "worker", "kill", "--signal", "KILL", "worker")
    check(research(stack, run_id)["status"] == "running", "the job ended before the kill")
    saved.append(placed(stack.http, stock))

    stack.compose("--profile", "worker", "up", "--detach", "worker")
    wait_for("the job is finished", lambda: research(stack, run_id)["status"] in ENDED, 150)
    runs = stack.sql("SELECT count(*), max(attempts) FROM research_runs").strip()
    check(runs == "1|2", f"expected one run, tried twice, and got {runs}")
    account_is_right(stack, saved)
    return "job taken up again and finished once (no alert on main)"


def disk_full(stack: Stack) -> str:
    stack.up("disk", "api")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    # dd ends with an error when there is no room left, which is what we want.
    fill = "dd if=/dev/zero of=/var/lib/postgresql/drill-filler bs=1M 2>/dev/null || true"
    stack.execute("postgres", "sh", "-c", fill)

    # PostgreSQL still has room it set aside earlier, so writes go on until that is used up.
    status = None
    for _ in range(600):
        answer = order(stack.http, stock)
        check(answer is not None, "an order got no answer")
        assert answer is not None
        if answer.status_code != 200:
            status = answer.status_code
            break
        if answer.json()["status"] != "REJECTED":
            saved.append(answer.json()["id"])
    check(status is not None, "the disk was full and 600 orders were still accepted")
    refused(stack.http, stock)
    prices_move(stack)

    stack.compose("exec", "--no-TTY", "--user", "root", "disk", "rm", "/disk/drill-filler")
    wait_for("the database is back", lambda: stack.http.get("/readyz").is_success, 120)
    wait_for("orders work again", lambda: _accepted(stack, stock, saved))
    account_is_right(stack, saved)
    return f"writes refused ({status}), nothing saved was lost (no alert on main)"


def _accepted(stack: Stack, stock: str, saved: list[str]) -> bool:
    answer = order(stack.http, stock)
    if answer is None or answer.status_code != 200:
        return False
    if answer.json()["status"] != "REJECTED":
        saved.append(answer.json()["id"])
    return True


@dataclass(frozen=True)
class Case:
    run: Callable[[Stack], str]
    env: dict[str, str] = field(default_factory=dict)
    stand_ins: bool = False
    small_disk: bool = False


CASES = {
    "core-killed": Case(core_killed),
    "two-core": Case(two_core),
    "redis-lost": Case(redis_lost),
    "postgres-lost": Case(postgres_lost),
    "feed-stopped": Case(feed_stopped, stand_ins=True),
    "ai-slow": Case(
        ai_slow_or_over_budget,
        env={"DRILL_AI_SECONDS": "8", "CHAT_TOTAL_TIMEOUT_SECONDS": "5"},
        stand_ins=True,
    ),
    "worldmonitor-down": Case(worldmonitor_down, env={"WORLDMONITOR_URL": "http://gone:8080"}),
    "worker-killed": Case(
        worker_killed,
        env={"DRILL_AI_SECONDS": "15", "RESEARCH_IN_API": "false"},
        stand_ins=True,
    ),
    "disk-full": Case(disk_full, small_disk=True),
}
