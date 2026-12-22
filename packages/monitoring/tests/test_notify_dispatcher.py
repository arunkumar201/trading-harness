from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable
from datetime import timedelta
from pathlib import Path

import pytest

from harness_monitoring.clock import ManualClock, to_us
from harness_monitoring.db import Database
from harness_monitoring.notify.base import ChannelError, Notification
from harness_monitoring.notify.dispatcher import DeliveryPolicy, Dispatcher, RateLimited
from harness_monitoring.notify.inapp import InAppChannel
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.ops.metrics import Metrics
from test_notify_support import (
    QUICK,
    FakeChannel,
    delivery,
    enqueue,
    failing,
    make_dispatcher,
)
from test_notify_support import no_network as no_network

SECOND = timedelta(seconds=1)


async def _forever(_: Notification) -> None:
    await asyncio.sleep(3600)


async def _until(ready: object, *, within: float = 2.0) -> None:
    assert callable(ready)
    deadline = time.perf_counter() + within
    while not ready():
        assert time.perf_counter() < deadline, "timed out"
        await asyncio.sleep(0.002)


def test_sends_once_and_only_once(db: Database, clock: ManualClock) -> None:
    channel, metrics = FakeChannel(), Metrics()
    nid = enqueue(db, clock)
    dispatcher = make_dispatcher(db, clock, channel, metrics=metrics)
    assert asyncio.run(dispatcher.run_once()) == 1
    assert asyncio.run(dispatcher.run_once()) == 0
    assert delivery(db, nid)["status"] == "sent"
    assert len(channel.sent) == 1
    assert b'monitoring_deliveries_total{channel="fake",result="sent"} 1.0' in metrics.render()


def test_retry_timing_then_dead_letter(db: Database, clock: ManualClock) -> None:
    calls = []

    async def fail(_: Notification) -> None:
        calls.append(clock.now())
        raise ChannelError("busy")

    policy = DeliveryPolicy(max_attempts=5, first_delay=2 * SECOND, longest_delay=10 * SECOND)
    nid = enqueue(db, clock)
    dispatcher = make_dispatcher(db, clock, FakeChannel(behave=fail), policy=policy)
    for wait in (2, 4, 8, 10):
        asyncio.run(dispatcher.run_once())
        row = delivery(db, nid)
        assert (row["status"], row["last_error"]) == ("pending", "busy")
        assert row["next_attempt_us"] == to_us(clock.now() + wait * SECOND)
        clock.advance(wait * SECOND - timedelta(microseconds=1))
        assert asyncio.run(dispatcher.run_once()) == 0
        clock.advance(timedelta(microseconds=1))
    asyncio.run(dispatcher.run_once())

    assert len(calls) == 5
    assert delivery(db, nid)["status"] == "dead"
    [entry] = AuditLog(db, clock).entries(object_id=nid)
    assert entry.action == "notification.dead"
    assert entry.detail == {"channel": "fake", "attempts": 5, "error": "busy"}
    clock.advance(timedelta(days=1))
    assert asyncio.run(dispatcher.run_once()) == 0


def test_jitter_shortens_the_wait_by_up_to_half(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock)
    channel = FakeChannel(behave=failing(ChannelError("busy")))
    asyncio.run(make_dispatcher(db, clock, channel, jitter=0.0).run_once())
    assert delivery(db, nid)["next_attempt_us"] == to_us(clock.now() + SECOND)


def test_a_permanent_error_is_dead_at_once(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock)
    channel = FakeChannel(behave=failing(ChannelError("bad key", retryable=False)))
    asyncio.run(make_dispatcher(db, clock, channel).run_once())
    row = delivery(db, nid)
    assert (row["status"], row["attempts"]) == ("dead", 1)


def test_a_rate_limit_pauses_the_whole_channel(db: Database, clock: ManualClock) -> None:
    channel = FakeChannel(behave=failing(RateLimited("slow down", retry_after=30 * SECOND)))
    ids = [enqueue(db, clock, key=str(n)) for n in range(3)]
    policy = DeliveryPolicy(channel_limit=1)
    dispatcher = make_dispatcher(db, clock, channel, policy=policy)
    assert asyncio.run(dispatcher.run_once()) == 1
    assert [delivery(db, i)["attempts"] for i in ids] == [1, 0, 0]
    channel.behave = None
    clock.advance(29 * SECOND)
    assert asyncio.run(dispatcher.run_once()) == 0
    clock.advance(SECOND)
    assert asyncio.run(dispatcher.run_once()) == 3


def test_a_rate_limit_also_holds_what_arrives_during_the_pause(
    db: Database, clock: ManualClock
) -> None:
    channel = FakeChannel(behave=failing(RateLimited("slow down", retry_after=30 * SECOND)))
    enqueue(db, clock, key="first")
    dispatcher = make_dispatcher(db, clock, channel)
    asyncio.run(dispatcher.run_once())
    channel.behave = None
    later = enqueue(db, clock, key="later")
    assert asyncio.run(dispatcher.run_once()) == 0
    assert delivery(db, later)["attempts"] == 0
    clock.advance(30 * SECOND)
    assert asyncio.run(dispatcher.run_once()) == 2


def test_a_shorter_rate_limit_does_not_shorten_the_pause(db: Database, clock: ManualClock) -> None:
    waits = iter([30 * SECOND, 5 * SECOND])

    async def limited(_: Notification) -> None:
        raise RateLimited("slow down", retry_after=next(waits))

    channel = FakeChannel(behave=limited)
    for key in ("a", "b"):
        enqueue(db, clock, key=key)
    dispatcher = make_dispatcher(db, clock, channel)
    assert asyncio.run(dispatcher.run_once()) == 2
    channel.behave = None
    clock.advance(29 * SECOND)
    assert asyncio.run(dispatcher.run_once()) == 0
    clock.advance(SECOND)
    assert asyncio.run(dispatcher.run_once()) == 2


def test_a_crash_after_the_claim_is_sent_again(
    db: Database, clock: ManualClock, db_path: Path
) -> None:
    nid = enqueue(db, clock, "in_app", "fake")
    crashed = make_dispatcher(db, clock, InAppChannel(db, clock), FakeChannel())
    [claim] = crashed._claim("in_app", 10)
    crashed._claim("fake", 10)
    asyncio.run(InAppChannel(db, clock).send(claim.notification))  # sent, but never saved as sent
    assert delivery(db, nid)["status"] == "sending"

    with_new_process = Database(db_path)
    channel, inbox = FakeChannel(), InAppChannel(with_new_process, clock)
    restarted = make_dispatcher(with_new_process, clock, channel, inbox)
    assert asyncio.run(restarted.run_once()) == 0  # the lease still holds
    clock.advance(timedelta(seconds=60))
    assert asyncio.run(restarted.run_once()) == 2
    assert len(channel.sent) == 1
    assert len(inbox.list()) == 1
    assert delivery(db, nid, "in_app")["status"] == "sent"
    with_new_process.close()


def test_a_message_that_keeps_crashing_the_process_is_given_up(
    db: Database, clock: ManualClock
) -> None:
    nid = enqueue(db, clock)
    dispatcher = make_dispatcher(db, clock, FakeChannel(), policy=DeliveryPolicy(max_attempts=2))
    for _ in range(2):
        assert len(dispatcher._claim("fake", 1)) == 1
        clock.advance(timedelta(minutes=2))
    assert asyncio.run(dispatcher.run_once()) == 0
    assert delivery(db, nid)["status"] == "dead"
    assert len(AuditLog(db, clock).entries(object_id=nid)) == 1


def test_a_late_result_can_not_overwrite_the_new_owner(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock)
    dispatcher = make_dispatcher(db, clock, FakeChannel())
    [old] = dispatcher._claim("fake", 1)
    clock.advance(timedelta(minutes=2))
    [new] = dispatcher._claim("fake", 1)
    dispatcher._save(old, ChannelError("late", retryable=False))
    assert delivery(db, nid)["status"] == "sending"
    dispatcher._save(new, None)
    assert delivery(db, nid)["status"] == "sent"


def test_two_dispatchers_share_the_work(clock: ManualClock, db_path: Path) -> None:
    """Two threads, two connections and one file, as two processes would have."""
    channels = [FakeChannel(), FakeChannel()]
    databases = [Database(db_path), Database(db_path)]
    for n in range(100):
        enqueue(databases[0], clock, key=str(n))
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def work(i: int) -> None:
        try:
            dispatcher = make_dispatcher(databases[i], clock, channels[i])
            barrier.wait()
            asyncio.run(dispatcher.run_once())
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    sent = [n.notification_id for channel in channels for n in channel.sent]
    assert len(sent) == len(set(sent)) == 100
    for database in databases:
        database.close()


def test_a_disabled_or_unknown_channel_never_builds_a_queue(
    db: Database, clock: ManualClock
) -> None:
    telegram = FakeChannel("telegram", enabled=False)
    metrics = Metrics()
    old = enqueue(db, clock, "telegram", "removed")
    dispatcher = make_dispatcher(db, clock, telegram, metrics=metrics)
    asyncio.run(dispatcher.run_once())
    assert delivery(db, old, "telegram")["status"] == "skipped"
    assert delivery(db, old, "removed")["status"] == "skipped"
    assert b'channel="telegram",result="skipped"} 1.0' in metrics.render()

    telegram.enabled = True
    new = enqueue(db, clock, "telegram", key="k2")
    asyncio.run(dispatcher.run_once())
    assert [n.notification_id for n in telegram.sent] == [new]


def test_an_old_message_goes_to_the_inbox_only(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock, "in_app", "fake")
    clock.advance(timedelta(hours=1, seconds=1))
    channel, inbox = FakeChannel(), InAppChannel(db, clock)
    asyncio.run(make_dispatcher(db, clock, channel, inbox).run_once())
    row = delivery(db, nid)
    assert (row["status"], row["last_error"]) == ("skipped", "too old to send")
    assert channel.sent == []
    assert len(inbox.list()) == 1


def test_a_retry_also_goes_stale(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock)
    channel = FakeChannel(behave=failing(ChannelError("busy")))
    dispatcher = make_dispatcher(db, clock, channel)
    asyncio.run(dispatcher.run_once())
    clock.advance(timedelta(hours=2))
    asyncio.run(dispatcher.run_once())
    assert delivery(db, nid)["status"] == "skipped"


def test_a_hanging_send_times_out(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock)
    asyncio.run(make_dispatcher(db, clock, FakeChannel(behave=_forever), policy=QUICK).run_once())
    row = delivery(db, nid)
    assert (row["status"], row["last_error"]) == ("pending", "no answer within 0.05 s")


def test_a_send_that_ignores_cancellation_is_left_behind(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock)
    release = asyncio.Event()

    async def stubborn(_: Notification) -> None:
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                continue
        raise RuntimeError("too late to matter")

    async def scenario() -> None:
        dispatcher = make_dispatcher(db, clock, FakeChannel(behave=stubborn), policy=QUICK)
        await asyncio.wait_for(dispatcher.run_once(), 1)
        assert delivery(db, nid)["status"] == "pending"
        release.set()
        await _until(lambda: not dispatcher._abandoned)

    asyncio.run(scenario())


def test_a_hanging_channel_delays_nobody_else(db: Database, clock: ManualClock) -> None:
    """The hanging channel is full, and the inbox still gets each new message at once."""
    inbox, other = InAppChannel(db, clock), FakeChannel("other")
    policy = DeliveryPolicy(channel_limit=2, poll_interval=30 * SECOND, shutdown_grace=timedelta(0))
    dispatcher = make_dispatcher(
        db, clock, FakeChannel("stuck", _forever), inbox, other, policy=policy
    )

    async def scenario() -> None:
        stop = asyncio.Event()
        running = asyncio.create_task(dispatcher.run(stop))
        for n in range(20):
            enqueue(db, clock, "stuck", "in_app", "other", key=str(n))
            dispatcher.wake()
            await _until(lambda n=n: len(inbox.list()) == len(other.sent) == n + 1)
        stop.set()
        await asyncio.wait_for(running, 1)

    asyncio.run(scenario())
    assert db.all("SELECT 1 FROM deliveries WHERE status='sending'") == []


def test_the_channel_limit_holds(db: Database, clock: ManualClock) -> None:
    now = peak = 0

    async def slow(_: Notification) -> None:
        nonlocal now, peak
        now += 1
        peak = max(peak, now)
        await asyncio.sleep(0.002)
        now -= 1

    for n in range(12):
        enqueue(db, clock, key=str(n))
    policy = DeliveryPolicy(channel_limit=3)
    channel = FakeChannel(behave=slow)
    asyncio.run(make_dispatcher(db, clock, channel, policy=policy).run_once())
    assert (peak, len(channel.sent)) == (3, 12)


def test_wake_from_another_thread(db: Database, clock: ManualClock, db_path: Path) -> None:
    channel = FakeChannel()
    dispatcher = make_dispatcher(
        db, clock, channel, policy=DeliveryPolicy(poll_interval=60 * SECOND)
    )
    dispatcher.wake()  # harmless before the start

    def producer() -> None:
        database = Database(db_path)
        enqueue(database, clock)
        dispatcher.wake()
        database.close()

    async def scenario() -> None:
        stop = asyncio.Event()
        running = asyncio.create_task(dispatcher.run(stop))
        await asyncio.sleep(0.02)
        thread = threading.Thread(target=producer)
        thread.start()
        await _until(lambda: channel.sent)
        thread.join()
        with pytest.raises(RuntimeError):
            await dispatcher.run(stop)
        stop.set()
        await running

    asyncio.run(scenario())
    dispatcher.wake()  # and after the end


def test_the_loop_finds_work_without_a_wake(db: Database, clock: ManualClock) -> None:
    channel = FakeChannel()

    async def scenario() -> None:
        stop = asyncio.Event()
        dispatcher = make_dispatcher(db, clock, channel, policy=QUICK)
        running = asyncio.create_task(dispatcher.run(stop))
        await asyncio.sleep(0.01)
        enqueue(db, clock)
        await _until(lambda: channel.sent)
        stop.set()
        await running

    asyncio.run(scenario())


def test_the_loop_survives_a_database_error(
    db: Database, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = FakeChannel()
    dispatcher = make_dispatcher(db, clock, channel, policy=QUICK)
    real, failures = dispatcher._start_due, [OSError("disk"), ValueError("odd")]

    def flaky() -> int:
        if failures:
            raise failures.pop()
        return real()

    monkeypatch.setattr(dispatcher, "_start_due", flaky)

    async def scenario() -> None:
        stop = asyncio.Event()
        running = asyncio.create_task(dispatcher.run(stop))
        enqueue(db, clock)
        await _until(lambda: channel.sent)
        stop.set()
        await running

    asyncio.run(scenario())


@pytest.mark.parametrize("how", ["stop", "cancel"])
@pytest.mark.parametrize(("seconds", "status"), [(0.02, "sent"), (3600, "pending")])
def test_shutdown_finishes_or_releases(
    db: Database, clock: ManualClock, how: str, seconds: float, status: str
) -> None:
    started = asyncio.Event()

    async def slow(_: Notification) -> None:
        started.set()
        await asyncio.sleep(seconds)

    policy = DeliveryPolicy(shutdown_grace=timedelta(milliseconds=200))
    dispatcher = make_dispatcher(db, clock, FakeChannel(behave=slow), policy=policy)
    nid = enqueue(db, clock)

    async def scenario() -> None:
        stop = asyncio.Event()
        running = asyncio.create_task(dispatcher.run(stop))
        await started.wait()
        if how == "stop":
            stop.set()
        else:
            running.cancel()
        waiting: Awaitable[object] = asyncio.gather(running, return_exceptions=True)
        await asyncio.wait_for(waiting, 2)

    asyncio.run(scenario())
    assert delivery(db, nid)["status"] == status
    after = FakeChannel()
    asyncio.run(make_dispatcher(db, clock, after).run_once())  # no lease to wait for
    assert len(after.sent) == (status == "pending")


def test_wrong_set_up_is_refused(db: Database, clock: ManualClock, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="same name"):
        make_dispatcher(db, clock, FakeChannel(), FakeChannel())
    with pytest.raises(ValueError, match="lease"):
        DeliveryPolicy(send_timeout=60 * SECOND, lease=60 * SECOND)
    other = Database(tmp_path / "other.db")
    with pytest.raises(ValueError, match="own Database"):
        Dispatcher(db, clock, [], Metrics(), AuditLog(other, clock))
    other.close()
