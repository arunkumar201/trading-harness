"""One function per failure: break it, check what the app does, mend it, check again."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
from stack import APP, Stack, check, wait_for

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


def order_at_core(core: httpx.Client, stock: str) -> httpx.Response | None:
    """The same, straight to one core process, as the API sends it."""
    key = new_key()
    ticket = {"symbol": stock, "side": "BUY", "quantity": 1, "client_order_id": key}
    body = {"command": {"type": "PlaceOrder", "ticket": ticket}, "sender": {"kind": "token"}}
    try:
        return core.post("/commands", json=body, headers={"Idempotency-Key": key})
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
    # Core compares the books when it starts, and halts the account when they differ.
    check(trading_state(stack) == "ACTIVE", "trading was stopped")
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


def send_again(stack: Stack, stock: str, keys: list[str]) -> list[str]:
    """A client that can't tell what became of an order sends the same one again. It must not be
    placed twice."""
    placed_ids = []
    for key in keys:
        again = [order(stack.http, stock, key) for _ in range(2)]
        ids = {a.json()["id"] for a in again if a is not None and a.status_code == 200}
        check(len(ids) == 1, f"the same order sent twice gave {len(ids)} orders")
        placed_ids.extend(ids)
    time.sleep(1.1)  # past the limit on orders a second
    return placed_ids


def orders_work(stack: Stack, stock: str, saved: list[str], seconds: float = 90) -> None:
    """Core starts again when it lost its lease, and first waits for the old one to run out."""

    def accepted() -> bool:
        answer = order(stack.http, stock)
        if answer is None or answer.status_code != 200:
            return False
        if answer.json()["status"] != "REJECTED":
            saved.append(answer.json()["id"])
        return True

    wait_for("orders work again", accepted, seconds)
    time.sleep(1.1)


def prices_are_stale(stack: Stack) -> None:
    """No price comes in, and every old one says so."""

    def all_stale() -> bool:
        analyses = live(stack, 1)[0]["analyses"]
        return bool(analyses) and all(a["status"] == "stale" for a in analyses)

    wait_for("every price is marked stale", all_stale, 45)
    check(not any(u["analyses"] for u in live(stack)[1:]), "prices still move without a feed")


def prices_return(stack: Stack) -> None:
    wait_for("prices move again", lambda: any(u["analyses"] for u in live(stack, 2)[1:]))


def prices_move(stack: Stack) -> None:
    changes = live(stack)[1:]
    check(any(u["analyses"] for u in changes), "prices have stopped moving")


def trading_state(stack: Stack) -> str:
    return str(stack.get("/api/v1/services")["trading"]["state"])


def tool(stack: Stack, name: str, /, **arguments: Any) -> dict[str, Any]:
    response = stack.http.post(f"/api/v1/tools/{name}", json={"arguments": arguments})
    response.raise_for_status()
    data: dict[str, Any] = response.json()["data"]
    return data


def watch_feed(stack: Stack, stock: str) -> None:
    """The app's own alert on a silent feed."""
    trigger = {"kind": "stale_feed", "seconds": 30}
    tool(stack, "create_alert", name="Drill", instrument_id=f"NSE:{stock}", trigger=trigger)


def feed_alert_came(stack: Stack) -> None:
    wait_for("the stale feed alert is in the inbox", lambda: _messages(stack), 90)
    check(_messages(stack) == 1, f"the stale feed alert came {_messages(stack)} times")
    stack.alerts.append("stale feed alert in the app's inbox")


def _messages(stack: Stack) -> int:
    return len(tool(stack, "list_notifications")["notifications"])


# --- the failures ---------------------------------------------------------------------------------


def core_killed(stack: Stack) -> str:
    stack.up(*APP, "prometheus")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]

    def keep_sending() -> str:
        """Orders, one after another, until one isn't saved for sure. Returns that one's key."""
        while True:
            key = new_key()
            answer = order(stack.http, stock, key)
            if answer is None or answer.status_code != 200:
                return key
            saved.append(answer.json()["id"])
            # The account shows its newest 100 finished orders, so don't make more than that.
            time.sleep(0.2)

    with ThreadPoolExecutor(4) as pool:
        sending = [pool.submit(keep_sending) for _ in range(4)]
        wait_for("orders are flowing", lambda: len(saved) > 8)
        check(not any(f.done() for f in sending), "an order failed before the kill")
        stack.kill("core")
        unanswered = [f.result() for f in sending]
    status = refused(stack.http, stock)
    prices_move(stack)
    stack.get("/api/v1/paper/account")  # it can still be read
    # Prometheus doesn't watch core itself, so this alert depends on somebody sending orders.
    stack.alert_fires("ApiErrors", seconds=900, meanwhile=lambda: order(stack.http, stock))

    stack.up("core")
    saved.extend(send_again(stack, stock, unanswered))
    saved.append(placed(stack.http, stock))
    account_is_right(stack, saved)
    return f"orders refused ({status}), prices moved, no saved order lost or doubled"


def core_paused(stack: Stack) -> str:
    """Frozen for longer than its lease, core must not go on writing when it wakes up."""
    stack.up(*APP)
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    key = new_key()
    with stack.paused("core"):
        answer = order(stack.http, stock, key)  # as long as the API waits, which is over a lease
        check(answer is not None, "an order got no answer at all")
        assert answer is not None
        check(answer.status_code == 503, f"an order was not refused: {answer.text}")
        code = answer.json()["error"]["code"]
        check(code == "outcome_unknown", f"the API was sure about an order it can't know: {code}")
        prices_move(stack)
    orders_work(stack, stock, saved)
    saved.extend(send_again(stack, stock, [key]))
    account_is_right(stack, saved)
    return "the API said that it can't tell, and the same order again was placed once"


def two_core(stack: Stack) -> str:
    stack.up(*APP)
    second = stack.second_core()
    stock = symbol(stack)
    saved: list[str] = []
    began = time.monotonic()
    while time.monotonic() - began < 20:  # longer than a lease, so the first one has to renew it
        answer = order_at_core(second, stock)
        check(
            answer is not None and answer.status_code == 503,
            f"a second core took an order while the first one owns the account: {answer!r}",
        )
        saved.append(placed(stack.http, stock))
        time.sleep(1)

    with stack.paused("core"):
        wait_for("the second core takes over", lambda: second.get("/readyz").is_success)
        answer = order_at_core(second, stock)
        check(answer is not None and answer.status_code == 200, f"it takes no orders: {answer!r}")
        assert answer is not None
        saved.append(answer.json()["id"])
    # The first one wakes up and still thinks that it owns the account.
    late = order_at_core(stack.core, stock)
    check(late is None or late.status_code == 503, f"the old owner still writes: {late!r}")
    account_is_right(stack, saved)
    return f"{len(saved)} orders, only from the owner of the lease, and the other took over"


def redis_lost(stack: Stack) -> str:
    stack.up(*APP, "prometheus", "redis-exporter")
    return _without_redis(stack, lambda: _stopped(stack, "redis"), "RedisDown")


def redis_paused(stack: Stack) -> str:
    stack.up(*APP, "prometheus", "redis-exporter")
    # The exporter hangs too, and then Prometheus says that instead.
    return _without_redis(stack, lambda: stack.paused("redis"), "RedisDown", "ServiceDown")


@contextmanager
def _stopped(stack: Stack, service: str) -> Iterator[None]:
    stack.stop(service)
    try:
        yield
    finally:
        stack.start(service)


def _without_redis(
    stack: Stack, broken: Callable[[], AbstractContextManager[None]], *alerts: str
) -> str:
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    prices_move(stack)
    with broken():
        saved.append(placed(stack.http, stock))
        prices_are_stale(stack)  # they come over Redis
        check(stack.get("/readyz")["checks"]["redis"] == "down", "readyz doesn't say Redis is down")
        stack.alert_fires(*alerts, job="redis")

    prices_return(stack)
    unsent = "SELECT count(*) FROM outbox WHERE published_at IS NULL"
    wait_for("the events that waited are sent", lambda: int(stack.sql(unsent)) == 0, 90)
    stack.alert_ends(*alerts, job="redis")
    account_is_right(stack, saved)
    return "orders saved, prices marked stale, waiting events sent later"


def postgres_lost(stack: Stack) -> str:
    stack.up(*APP, "prometheus", "postgres-exporter")
    return _without_postgres(stack, lambda: _stopped(stack, "postgres"), "PostgresDown")


def postgres_paused(stack: Stack) -> str:
    stack.up(*APP, "prometheus", "postgres-exporter")
    broken = "PostgresDown", "ServiceDown"  # the exporter hangs too
    return _without_postgres(stack, lambda: stack.paused("postgres"), *broken)


def _without_postgres(
    stack: Stack, broken: Callable[[], AbstractContextManager[None]], *alerts: str
) -> str:
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    key = new_key()
    with broken():
        answer = order(stack.http, stock, key)
        check(answer is not None, "an order got no answer at all")
        assert answer is not None
        check(answer.status_code == 503, f"an order was not refused: {answer.text}")
        check(trading_state(stack) == "HALTED", "trading is not HALTED without a database")
        prices_move(stack)
        stack.alert_fires(*alerts, job="postgres")

    wait_for("the database is back", lambda: stack.http.get("/readyz").is_success)
    stack.alert_ends(*alerts, job="postgres")
    orders_work(stack, stock, saved)
    saved.extend(send_again(stack, stock, [key]))
    account_is_right(stack, saved)
    count = len(stack.get("/api/v1/paper/account")["orders"])
    check(count == len(saved), f"{count} orders in the account, and {len(saved)} were saved")
    return "orders refused (503) and HALTED, prices moved, the same order again was placed once"


def postgres_slow(stack: Stack) -> str:
    return _slow_store(stack, "postgres")


def redis_slow(stack: Stack) -> str:
    return _slow_store(stack, "redis")


def _slow_store(stack: Stack, store: str) -> str:
    stack.up(*APP)
    stock = symbol(stack)
    saved, longest = [placed(stack.http, stock)], 0.0
    with stack.slow(store):
        for _ in range(15):  # longer than a lease
            began = time.monotonic()
            saved.append(placed(stack.http, stock))
            longest = max(longest, time.monotonic() - began)
            time.sleep(1)
        prices_move(stack)
        check(trading_state(stack) == "ACTIVE", "trading stopped, though the store only was slow")
    account_is_right(stack, saved)
    return f"every order saved, the slowest after {longest:.1f}s, and prices moved"


def feed_stopped(stack: Stack) -> str:
    stack.up(*APP)
    return _without_feed(stack, stack.without_feed)


def market_paused(stack: Stack) -> str:
    stack.up(*APP, "prometheus")
    return _without_feed(stack, lambda: stack.paused("market"), "ServiceDown")


def _without_feed(
    stack: Stack, broken: Callable[[], AbstractContextManager[None]], *alerts: str
) -> str:
    stock = symbol(stack)
    watch_feed(stack, stock)
    prices_move(stack)
    with broken():
        prices_are_stale(stack)
        saved = [placed(stack.http, stock)]  # for a later close, never on the old price
        account_is_right(stack, saved)
        feed_alert_came(stack)
        if alerts:
            stack.alert_fires(*alerts, job="market")
    prices_return(stack)
    if alerts:
        stack.alert_ends(*alerts, job="market")
    return "prices marked stale, and no fill on an old price"


def ai_slow_or_over_budget(stack: Stack) -> str:
    stack.up(*APP)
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
    return "chat gave up in time, research stopped at its token budget"


ENDED = ("done", "failed", "cancelled")


def start_research(stack: Stack, stock: str) -> str:
    return str(tool(stack, "start_research", symbol=stock)["run_id"])


def research(stack: Stack, run_id: str) -> dict[str, Any]:
    return tool(stack, "get_research_report", run_id=run_id)


def worldmonitor_down(stack: Stack) -> str:
    stack.up(*APP)
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    meta = stack.get("/api/v1/intelligence/events")["meta"]
    check(meta["health"] != "ok", f"WorldMonitor is gone but its health is ok: {meta}")
    check(not stack.get("/api/v1/intelligence/events")["events"], "events came from nowhere")
    prices_move(stack)
    account_is_right(stack, saved)
    return f"health {meta['health']}, orders and prices unaffected"


def worker_killed(stack: Stack) -> str:
    stack.up(*APP, "worker")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    run_id = start_research(stack, stock)
    wait_for("the worker takes the job", lambda: research(stack, run_id)["status"] == "running")
    time.sleep(1)
    stack.kill("worker")
    check(research(stack, run_id)["status"] == "running", "the job ended before the kill")
    saved.append(placed(stack.http, stock))

    stack.start("worker")
    wait_for("the job is finished", lambda: research(stack, run_id)["status"] in ENDED, 150)
    runs = stack.sql("SELECT count(*), max(attempts) FROM research_runs").strip()
    check(runs == "1|2", f"expected one run, tried twice, and got {runs}")
    account_is_right(stack, saved)
    return "job taken up again and finished once"


def disk_full(stack: Stack) -> str:
    stack.up("disk", *APP, "prometheus")
    stock = symbol(stack)
    saved = [placed(stack.http, stock)]
    stack.fill_disk()

    def refused_now() -> int | None:
        answer = order(stack.http, stock)
        check(answer is not None, "an order got no answer")
        assert answer is not None
        if answer.status_code != 200:
            return answer.status_code
        if answer.json()["status"] != "REJECTED":
            saved.append(answer.json()["id"])
        return None

    # PostgreSQL still has room it set aside earlier, so writes go on until that is used up.
    status = next((found for _ in range(600) if (found := refused_now())), None)
    check(status is not None, "the disk was full and 600 orders were still accepted")
    prices_move(stack)
    stack.alert_fires("ApiErrors", seconds=900, meanwhile=refused_now)

    stack.empty_disk()
    wait_for("the database is back", lambda: stack.http.get("/readyz").is_success, 120)
    orders_work(stack, stock, saved)
    account_is_right(stack, saved)
    return f"writes refused ({status}), prices moved, nothing saved was lost"


@dataclass(frozen=True)
class Case:
    run: Callable[[Stack], str]
    no_alert: str = ""
    """Why no alert is checked. Every case has this or checks one."""
    env: dict[str, str] = field(default_factory=dict)
    stand_ins: bool = False
    small_disk: bool = False


_NOT_WATCHED = "no alert exists: Prometheus doesn't watch core"

CASES = {
    "core-killed": Case(core_killed),
    "core-paused": Case(core_paused, _NOT_WATCHED),
    "two-core": Case(two_core, "none is due: the second one only waits"),
    "redis-lost": Case(redis_lost),
    "redis-paused": Case(redis_paused),
    "redis-slow": Case(redis_slow, "no alert exists for a slow Redis"),
    "postgres-lost": Case(postgres_lost),
    "postgres-paused": Case(postgres_paused),
    "postgres-slow": Case(
        postgres_slow, "ApiSlow needs 10 minutes of slow requests, so it is not waited for"
    ),
    "feed-stopped": Case(feed_stopped, stand_ins=True),
    "market-paused": Case(market_paused),
    "ai-slow": Case(
        ai_slow_or_over_budget,
        "no alert exists for the AI model",
        env={"DRILL_AI_SECONDS": "8", "CHAT_TOTAL_TIMEOUT_SECONDS": "5", "RESEARCH_IN_API": "true"},
        stand_ins=True,
    ),
    "worldmonitor-down": Case(
        worldmonitor_down,
        "no alert exists for WorldMonitor",
        env={"WORLDMONITOR_URL": "http://gone:8080"},
    ),
    "worker-killed": Case(
        worker_killed,
        "no alert exists: Prometheus finds workers by name, and a dead one has none",
        env={"DRILL_AI_SECONDS": "15"},
        stand_ins=True,
    ),
    "disk-full": Case(disk_full, small_disk=True),
}
