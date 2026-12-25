"""Alerts as the app runs them: on live prices, through the tools that the web app calls."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from api_support import PROVIDER, Client, Connect, ScriptedModel, Step, client_for, until
from harness.calendar import SessionCalendar
from harness_api import alerts
from harness_api.alert_storage import FileHome
from harness_api.context import FIRST_ORGANISATION
from harness_api.live import Feed
from harness_api.settings import Settings
from harness_api.worker import __main__ as worker
from harness_market import InstrumentId, LiveHub, Phase, Quality
from harness_market import Quote as LiveQuote
from harness_market.session import IST
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.harness_bridge import HarnessCalendar, ProviderHistory
from harness_monitoring.notify.base import Notification
from harness_monitoring.notify.settings import NotifySettings, SettingsError
from harness_monitoring.notify.webhook import WebhookChannel
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringTools
from pydantic import ValidationError

SYMBOL = "ZELQORA"
ABOVE = {"kind": "price_level", "side": "above", "level": 0.05}
# What the web app sends, in apps/web/src/features/alerts/server-rules.ts.
ALERT = {"name": "Any price", "instrument_id": f"NSE:{SYMBOL}", "trigger": ABOVE}
WEBHOOK = {
    "HARNESS_NOTIFY_WEBHOOK_ENABLED": "true",
    "HARNESS_NOTIFY_WEBHOOK_URL": "https://hooks.example/alerts",
    "HARNESS_NOTIFY_WEBHOOK_SIGNING_KEY": "whsec_" + "QUFB" * 8,
}
PASSWORD = "correct horse battery"


async def call(client: Client, tool: str, /, **arguments: Any) -> dict[str, Any]:
    reply = await client.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})
    assert reply.status_code == 200, reply.text
    data: dict[str, Any] = reply.json()["data"]
    return data


async def message(client: Client) -> dict[str, Any]:
    async def came() -> bool:
        return bool((await call(client, "list_notifications"))["notifications"])

    await until(came, 20)
    (found,) = (await call(client, "list_notifications", limit=200))["notifications"]
    return dict(found)


async def test_a_live_price_becomes_a_message_in_the_app(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        made = (await call(client, "create_alert", **ALERT))["alert"]
        assert (made["status"], made["fired_on_sample"]) == ("active", False)
        assert made["channels"] == ["in_app"], "no other channel is set up"
        found = await message(client)
        assert found["title"].startswith(f"[SAMPLE] {SYMBOL} is at") and found["is_sample"]

        (listed,) = (await call(client, "list_alerts", limit=200))["alerts"]
        assert (listed["status"], listed["fired_on_sample"]) == ("active", True)
        assert await call(client, "mark_notifications_read", notification_ids=[found["id"]]) == {
            "changed": 1
        }
        assert (await call(client, "list_notifications"))["unread"] == 0

        text = (await client.get("/metrics")).text
        assert 'monitoring_alert_firings_total{kind="price_level"} 1.0' in text
        assert 'monitoring_deliveries_total{channel="in_app",result="sent"} 1.0' in text
        services = (await client.get("/api/v1/services")).json()["services"]
        (status,) = [s for s in services if s["name"] == "monitoring"]
        assert status["health"] == "ok", status["detail"]
        (entry, *_) = (await call(client, "list_audit_log", object_id=made["id"]))["entries"][::-1]
        assert (entry["actor"], entry["action"]) == ("local", "alert.created")

    async with connect() as client:  # a restart
        assert (await call(client, "list_alerts"))["alerts"][0]["id"] == made["id"]


async def test_an_alert_that_could_never_fire_is_refused(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=0) as client:
        reply = await client.post("/api/v1/tools/create_alert", json={"arguments": ALERT})
        assert reply.status_code == 400
        assert "live prices" in reply.json()["error"]["message"]
        # News and the account need no live price.
        loss = {"kind": "daily_loss"}
        assert (await call(client, "create_alert", name="x", trigger=loss))["alert"]
        news = {"kind": "event", "keywords": ["merger"]}
        assert (await call(client, "create_alert", name="x", trigger=news))["alert"]


@pytest.mark.parametrize(("ticks", "on_server"), [(0, False), (50, True)])
async def test_price_alerts_are_on_the_server_only_with_a_live_feed(
    connect: Connect, ticks: int, on_server: bool
) -> None:
    """With no feed the web app keeps them itself, on each day's close."""
    async with connect(live_sample_ticks_per_second=ticks) as client:
        services = (await client.get("/api/v1/services")).json()["services"]
        (found,) = [s for s in services if s["name"] == "monitoring"]
        assert (found["health"] != "not_configured") is on_server, found["detail"]


async def test_a_viewer_reads_alerts_and_changes_none(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        client.headers["Origin"] = "http://localhost"
        assert (await client.post("/api/v1/session", json={"password": PASSWORD})).is_success
        for role in ("admin", "viewer"):  # the first user has to be an admin
            person = {"name": f"a-{role}", "role": role, "password": PASSWORD, "temporary": False}
            assert (await client.post("/api/v1/users", json=person)).status_code == 201
        viewer = client_for(client)
        viewer.headers["Origin"] = "http://localhost"
        login = {"name": "a-viewer", "password": PASSWORD}
        assert (await viewer.post("/api/v1/session", json=login)).is_success

        assert await call(viewer, "list_alerts") == {"alerts": []}
        assert await call(viewer, "list_notifications") == {"notifications": [], "unread": 0}
        closed = {t.name for t in client.services.registry.tools() if t.effect != "read"}
        assert {"create_alert", "delete_alert", "mark_notifications_read"} <= closed
        for tool in closed | {"run_backtest"}:
            reply = await viewer.post(f"/api/v1/tools/{tool}", json={"arguments": {}})
            assert reply.status_code == 403, tool


async def test_the_chat_reads_alerts_and_changes_none(connect: Connect) -> None:
    model = ScriptedModel(steps=[])
    async with connect(model, live_sample_ticks_per_second=1) as client:
        alert = {"alert_id": (await call(client, "create_alert", **ALERT))["alert"]["id"]}
        model.steps = [
            Step(
                "",
                ("list_alerts", {}),
                ("create_alert", ALERT | {"name": "Another"}),
                ("set_alert_enabled", alert | {"enabled": False}),
                ("delete_alert", alert),
                ("mark_notifications_read", {"notification_ids": ["n1"]}),
            ),
            Step("Use the Alerts panel."),
        ]
        said = await client.ask("Delete my alert and set another one")
        ended = {data["name"]: data["ok"] for kind, data in said if kind == "tool_end"}
        assert ended.pop("list_alerts") and set(ended.values()) == {False} and len(ended) == 4
        (kept,) = (await call(client, "list_alerts"))["alerts"]
        assert (kept["id"], kept["status"]) == (alert["alert_id"], "active")


async def test_two_apps_on_one_file_send_an_alert_once(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alerts, "_RETRY_SECONDS", 0.05)

    async def quotes(client: Client) -> bool:
        found = client.services.alerts
        assert found is not None
        return b'monitoring_quotes_total{result="accepted"}' in found.service.metrics.render()

    async with connect(live_sample_ticks_per_second=500) as second_after:
        await until(lambda: quotes(second_after))
        async with connect(live_sample_ticks_per_second=500) as waiting:
            await call(waiting, "create_alert", **ALERT)
            assert (await message(waiting))["title"], "the first one fires what the second saved"
            assert not await quotes(waiting)
            running = second_after.services.alerts
            assert running is not None
            running._stop.set()
            await until(lambda: quotes(waiting))  # and it takes over


async def test_a_process_that_lost_its_turn_reports_no_old_failure(tmp_path: Path) -> None:
    """The next one checks now. What this one couldn't save is no longer its own to repair."""

    class Turn:
        taken = False
        lost = asyncio.Event()

        async def take(self) -> bool:
            first, self.taken = not self.taken, True
            return first

        async def keep(self) -> None:
            await self.lost.wait()

        async def give_back(self) -> None:
            pass

    home, turn = FileHome(tmp_path / "monitoring.db"), Turn()
    service = make_service(home)
    service.alerts.create(AlertSpec.model_validate(ALERT), "asha")
    here = alerts.Alerts(service, turn, home.checking, None)
    here.start()

    async def checks() -> bool:
        return service.engine.watched_instruments() != ()

    async def waits() -> bool:
        return service.engine.watched_instruments() == () and service.engine.storage_ok

    try:
        await until(checks)
        service.engine.storage_ok = False  # it was refused, because its turn is over
        turn.lost.set()
        await until(waits)
    finally:
        await here.close()
        home.close()


async def test_alerts_that_do_not_open_hold_up_no_other_organisation(tmp_path: Path) -> None:
    home = FileHome(tmp_path / "monitoring.db")

    def make(organisation: str) -> alerts.Alerts:
        if organisation.startswith("bad"):
            raise RuntimeError("the file is damaged")
        _, turn = home.open(organisation)
        return alerts.Alerts(make_service(home, organisation), turn, home.checking, None)

    names = [*(f"bad{number}" for number in range(9)), "good"]

    async def active() -> Iterable[str]:
        return names

    async def nothing() -> Any:
        return {}

    async def waits(*_: Any) -> None:
        await asyncio.Event().wait()

    every = alerts.AlertsByOrganisation(
        home,
        make(FIRST_ORGANISATION),
        make,
        active,
        SimpleNamespace(version=nothing, channels=nothing),  # type: ignore[arg-type]
        SimpleNamespace(run=waits),  # type: ignore[arg-type]
        look_every=0.01,
    )
    await every.start()

    async def opened() -> bool:
        return "good" in dict(every.services())

    async def closed() -> bool:
        return not await opened()

    try:
        await until(opened)
        names.remove("good")  # suspended
        await until(closed)
    finally:
        await every.close()


def make_service(home: FileHome, organisation: str = FIRST_ORGANISATION) -> MonitoringService:
    calendar = HarnessCalendar(SessionCalendar(assume_weekdays=True))
    storage, _ = home.open(organisation)
    return MonitoringService(storage, calendar, ProviderHistory(PROVIDER), standby=True)


async def test_the_worker_runs_no_alerts(database_url: str, tmp_path: Path) -> None:
    services = await worker.build_services(
        Settings(database_url=database_url, live_sample_ticks_per_second=0),
        worker.Overrides(warm_up=False),
        trading=False,
    )
    try:
        assert services.alerts is None
        assert not (tmp_path / "data" / "monitoring.db").exists()
    finally:
        await services.close()


async def test_a_channel_that_is_set_up_gets_new_alerts(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[Notification] = []

    async def send(_: WebhookChannel, notification: Notification) -> None:
        sent.append(notification)

    monkeypatch.setattr(WebhookChannel, "send", send)
    for name, value in WEBHOOK.items():
        monkeypatch.setenv(name, value)
    async with connect(live_sample_ticks_per_second=2000) as client:
        made = (await call(client, "create_alert", **ALERT))["alert"]
        assert made["channels"] == ["in_app", "webhook"]
        found = await message(client)

        async def delivered() -> bool:
            return bool(sent)

        await until(delivered)
        assert sent[0].notification_id == found["id"]


def test_notify_settings_come_from_the_env_file_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not any(
        getattr(Settings().notify, name).enabled for name in ("telegram", "email", "webhook")
    )
    lines = {**WEBHOOK, "HARNESS_NOTIFY_TELEGRAM_CHAT_ID": "from-file"}
    (tmp_path / ".env").write_text("".join(f"{k}={v}\n" for k, v in lines.items()))
    monkeypatch.setenv("HARNESS_NOTIFY_TELEGRAM_CHAT_ID", "from-environment")
    monkeypatch.setenv("HARNESS_NOTIFY_WEBHOOK_URL", "")  # as Compose passes an unset one
    settings = Settings()
    assert settings.notify.webhook.disabled_reason() is None
    assert settings.notify.telegram.chat_id == "from-environment"
    assert {
        WEBHOOK["HARNESS_NOTIFY_WEBHOOK_URL"],
        WEBHOOK["HARNESS_NOTIFY_WEBHOOK_SIGNING_KEY"],
    } <= set(settings.secret_values())


def test_a_bad_notify_setting_is_named_and_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARNESS_NOTIFY_WEBHOOK_URL", "http://secret-key.example")
    with pytest.raises((SettingsError, ValidationError)) as refused:
        Settings()
    assert "HARNESS_NOTIFY_WEBHOOK_URL" in str(refused.value)
    assert "secret-key" not in str(refused.value)


def test_the_example_settings_send_nothing() -> None:
    example = Path(__file__).parents[3] / ".env.example"
    settings = Settings(_env_file=example)  # type: ignore[call-arg]  # pydantic-settings takes it
    missing = settings.notify.describe_missing()
    assert all(missing[name] for name in ("telegram", "email", "webhook"))


@pytest.mark.parametrize("doubt", [Quality.SUSPECT, Quality.STALE])
async def test_a_doubtful_price_fires_no_alert(tmp_path: Path, doubt: Quality) -> None:
    opened = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    hub = LiveHub()
    prices = cast(Feed, SimpleNamespace(hub=hub, clock=lambda: opened + timedelta(seconds=2)))
    home = FileHome(tmp_path / "monitoring.db")
    run = alerts.open_alerts(home, FIRST_ORGANISATION, PROVIDER, prices, NotifySettings())
    tools = MonitoringTools(run.service)
    below = {"kind": "price_level", "side": "below", "level": "1350"}
    alert = {"name": "Low", "instrument_id": "NSE:INFY", "trigger": below}
    tools.call("create_alert", alert, actor="test")

    def price(value: int, second: int, quality: Quality) -> LiveQuote:
        at = opened + timedelta(seconds=second)
        name = InstrumentId("NSE:INFY")
        phase = Phase.CONTINUOUS
        return LiveQuote(name, Decimal(value), at, at, phase, "test", 1, quality=quality)

    def told() -> list[dict[str, Any]]:
        found = tools.call("list_notifications", {}, actor="test").data
        return list(found["notifications"])

    async def listening() -> bool:
        return hub.subscribers == 1

    async def came() -> bool:
        return bool(told())

    run.start()
    try:
        await until(listening)
        hub.publish_quote(price(140, 0, doubt))
        await asyncio.sleep(0.05)  # taken on its own: the hub keeps one price of a stock
        hub.publish_quote(price(1340, 1, Quality.OK))
        await until(came)
        (found,) = told()
        assert "₹1,340.00" in found["title"], found
    finally:
        await run.close()
        home.close()
