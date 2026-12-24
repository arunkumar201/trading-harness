"""An app in a process of its own, that stops dead at one step of an alert. See
``test_alert_storage``.

    python alert_process.py STEP FOLDER

It writes the file FOLDER/STEP when it is at that step, and stays there. Each message to the webhook
is a line in FOLDER/sent.
"""

import asyncio
import os
import sys
import threading
import time
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

from api_support import PROVIDER, make_provider
from harness.testing import SessionClock
from harness_api import alert_storage, alerts
from harness_api.app import create_app
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_monitoring.notify import dispatcher
from harness_monitoring.notify.base import Notification
from harness_monitoring.notify.webhook import WebhookChannel
from harness_monitoring.ops.audit import AuditLog

STEP, FOLDER = sys.argv[1], Path(sys.argv[2])


def at(step: str) -> None:
    if step == STEP:
        (FOLDER / step).touch()
        time.sleep(600)  # the test ends this process


def before(step: str, owner: Any, name: str, when: Any = lambda *_: True) -> None:
    real = getattr(owner, name)

    def stop_first(*arguments: Any, **named: Any) -> Any:
        if when(*arguments):
            at(step)
        return real(*arguments, **named)

    setattr(owner, name, stop_first)


async def send(_: WebhookChannel, notification: Notification) -> None:
    with (FOLDER / "sent").open("a") as sent:
        sent.write(f"{notification.notification_id}\n")
    at("sent")


# The firing is written and not yet committed.
before("firing", AuditLog, "record", lambda *a: a[2] == "alert.fired")
# It is committed, and nothing is on its way.
before("saved", dispatcher.Dispatcher, "_load")
# It was sent, and nobody has written that down.
before("marking", dispatcher.Dispatcher, "_mark_sent", lambda _, claim: claim.channel == "webhook")
WebhookChannel.send = send  # type: ignore[method-assign]

alert_storage._TTL = 1.5
alerts._RETRY_SECONDS = 0.1
second = timedelta(seconds=1)
dispatcher.DeliveryPolicy = partial(  # type: ignore[assignment,misc]
    dispatcher.DeliveryPolicy, send_timeout=second, lease=2 * second
)


async def main() -> None:
    app = create_app(
        Settings(
            database_url=os.environ["DATABASE_URL"],
            auto_migrate=False,
            live_sample_ticks_per_second=500,
            monitoring_db=FOLDER / "monitoring.db",
        ),
        Overrides(
            provider=PROVIDER,
            provider_factory=make_provider,
            clock=SessionClock(PROVIDER),
            warm_up=False,
        ),
    )
    async with app.router.lifespan_context(app):
        (FOLDER / f"up-{STEP}").touch()
        await asyncio.to_thread(threading.Event().wait)


asyncio.run(main())
