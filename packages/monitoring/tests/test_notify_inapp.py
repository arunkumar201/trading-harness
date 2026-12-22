from __future__ import annotations

import asyncio
import threading
from datetime import timedelta

from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.inapp import InAppChannel, InboxItem
from test_notify_support import enqueue, make_dispatcher
from test_notify_support import no_network as no_network


def _deliver(db: Database, clock: ManualClock, inbox: InAppChannel, *keys: str) -> list[str]:
    ids = [enqueue(db, clock, "in_app", key=key) for key in keys]
    asyncio.run(make_dispatcher(db, clock, inbox).run_once())
    return ids


def test_inbox_pages_and_unread(db: Database, clock: ManualClock) -> None:
    inbox = InAppChannel(db, clock)
    ids = _deliver(db, clock, inbox, *"abcdef")
    newest = inbox.list(limit=2)
    assert [i.notification.notification_id for i in newest] == [ids[5], ids[4]]
    assert [i.notification.notification_id for i in inbox.list(before_seq=newest[-1].seq)] == [
        ids[3], ids[2], ids[1], ids[0],
    ]  # fmt: skip
    assert [i.notification.notification_id for i in inbox.after(newest[-1].seq)] == [ids[5]]

    first_read = clock.now()
    assert inbox.mark_read([ids[0], ids[1], "unknown"]) == 2
    clock.advance(timedelta(minutes=1))
    assert inbox.mark_read([ids[0]]) == 0
    assert inbox.unread_count() == 4
    assert len(inbox.list(unread_only=True)) == 4
    assert inbox.list()[-1].read_at == first_read


def test_a_repeated_send_is_harmless(db: Database, clock: ManualClock) -> None:
    inbox = InAppChannel(db, clock)

    async def scenario() -> None:
        enqueue(db, clock, "in_app")
        async with inbox.subscribe() as items:
            await make_dispatcher(db, clock, inbox).run_once()
            item = await anext(items)
            await inbox.send(item.notification)
            await asyncio.sleep(0.01)
            assert items._live.empty()

    asyncio.run(scenario())
    assert len(inbox.list()) == 1


def test_a_slow_subscriber_loses_its_oldest_and_blocks_nobody(
    db: Database, clock: ManualClock
) -> None:
    inbox = InAppChannel(db, clock, queue_size=2)

    async def scenario() -> None:
        async with inbox.subscribe() as slow:
            for key in "abcde":
                enqueue(db, clock, "in_app", key=key)
            await make_dispatcher(db, clock, inbox).run_once()
            await asyncio.sleep(0)
            assert slow.dropped == 3
            assert [(await anext(slow)).seq, (await anext(slow)).seq] == [4, 5]
        assert not inbox._subscriptions

    asyncio.run(scenario())
    assert len(inbox.list()) == 5


def test_catching_up_has_no_gap_and_no_repeat(db: Database, clock: ManualClock) -> None:
    inbox = InAppChannel(db, clock)
    _deliver(db, clock, inbox, "a", "b", "c")

    async def scenario() -> list[int]:
        async with inbox.subscribe(after_seq=1) as items:
            # Arrives after the subscription but before its first read: in the backlog and live.
            enqueue(db, clock, "in_app", key="d")
            await make_dispatcher(db, clock, inbox).run_once()
            seen = [(await anext(items)).seq for _ in range(3)]
            enqueue(db, clock, "in_app", key="e")
            await make_dispatcher(db, clock, inbox).run_once()
            seen.append((await asyncio.wait_for(anext(items), 1)).seq)
            return seen

    assert asyncio.run(scenario()) == [2, 3, 4, 5]


def test_a_dispatcher_in_another_thread_reaches_the_subscriber(
    db: Database, clock: ManualClock
) -> None:
    inbox = InAppChannel(db, clock)

    async def scenario() -> InboxItem:
        async with inbox.subscribe() as items:
            thread = threading.Thread(target=_deliver, args=(db, clock, inbox, "a"))
            thread.start()
            item = await asyncio.wait_for(anext(items), 2)
            thread.join()
            return item

    assert asyncio.run(scenario()).seq == 1
