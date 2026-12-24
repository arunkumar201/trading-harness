"""Which alerts reach each person, and how: two people, quiet hours and a stand-in mail server."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from api_support import Client, Connect, client_for, until
from harness_api import personal_alerts
from harness_api.context import FIRST_ORGANISATION, Caller, Role, acting_as
from harness_api.db import AlertChoiceRow, AlertMailRow
from harness_api.personal_alerts import KINDS
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.notify.base import Notification
from harness_monitoring.notify.outbox import Outbox
from harness_monitoring.service import MonitoringService
from openid_support import FakeSmtp
from sqlalchemy import func, select
from test_account_mail import SMTP, settle
from test_organisations import BETA, OTHER_PASSWORD, OWN, sign_in, two

URL = "/api/v1/account/alerts"
NOON = datetime(2026, 12, 23, 6, 30, tzinfo=UTC)  # in India
ALL_OFF = dict.fromkeys(KINDS, (True, False))


def choices(
    *mailed: str, hidden: tuple[str, ...] = (), quiet: Any = None, zone: str = "Asia/Kolkata"
) -> dict[str, Any]:
    kinds = [{"kind": k, "in_app": k not in hidden, "email": k in mailed} for k in KINDS]
    return {
        "kinds": kinds,
        "quiet": {"start": quiet[0], "end": quiet[1]} if quiet else None,
        "time_zone": zone,
    }


class Office:
    """Mira and Ravi of the first organisation, and Asha of Beta. Time stands still."""

    def __init__(self, first: Client, other: Client, mail: FakeSmtp) -> None:
        self.first, self.other, self.mail = first, other, mail
        self.now = NOON
        self.personal = first.services.personal_alerts
        self.personal._now = lambda: self.now
        self._count = 0

    async def person(self, name: str) -> Client:
        users = self.first.services.logins.users
        await users.add(name, Role.TRADER, OTHER_PASSWORD, email=address(name))
        client = client_for(self.first)
        client.headers.update(OWN)
        assert await sign_in(client, name, OTHER_PASSWORD) == 204
        await settle(self.first)  # the notice about the sign-in
        self.mail.sent.clear()
        return client

    async def confirm(self, client: Client, to: str) -> None:
        assert (await client.post(f"{URL}/email")).is_success
        code = self.mail.to(to)[-1].get_content().split("in the app: ")[1].split()[0]
        answer = await client.post(f"{URL}/email/confirm", json={"code": code.lower()})
        assert answer.is_success and answer.json()["confirmed"] is True
        self.mail.sent.clear()

    def service(self, organisation: str = FIRST_ORGANISATION) -> MonitoringService:
        every = self.first.services.alerts_by_organisation
        assert every is not None
        return dict(every.services())[organisation]

    async def raise_one(
        self, trigger: dict[str, Any] | None, title: str, organisation: str = FIRST_ORGANISATION
    ) -> None:
        """A message in the inbox: of an alert with this trigger, or about a forecast."""
        service = self.service(organisation)
        self._count += 1
        ref = None
        if trigger is not None:
            spec = AlertSpec.model_validate(
                {"name": "x", "instrument_id": "NSE:ZELQORA", "trigger": trigger}
                if trigger["kind"] != "daily_loss"
                else {"name": "x", "trigger": trigger}
            )
            rule = service.alerts.create(spec, "test")
            ref = f"firing-{self._count}"
            service._api_db.execute(
                "INSERT INTO alert_firings(firing_id,dedupe_key,rule_id,fired_us,market_us,"
                "is_sample,title,body,detail) VALUES (?,?,?,1,1,0,'','','')",
                (ref, ref, rule.rule_id),
            )
        made = Outbox(service._api_db, SimpleNamespace(now=lambda: self.now)).enqueue(
            dedupe_key=str(self._count),
            kind="thesis" if trigger is None else "alert",
            title=title,
            body="More about it.",
            severity="info",
            channels=["nowhere"],
            ref_id=ref,
        )
        assert made is not None
        kind = "thesis" if trigger is None else "alert"
        await service.inbox.send(
            Notification(made, kind, title, "", "info", None, ref, False, self.now)
        )

    async def round(self, organisation: str = FIRST_ORGANISATION) -> None:
        with acting_as(Caller(organisation_id=organisation)):
            await self.personal.pass_on(self.service(organisation).inbox)

    def subjects(self, name: str) -> list[str]:
        return [str(message["Subject"]) for message in self.mail.to(address(name))]


def address(name: str) -> str:
    return f"{name}@acme.example"


PRICE = {"kind": "price_level", "side": "above", "level": 1}
LOSS = {"kind": "daily_loss"}


@pytest.fixture
async def office(connect: Connect, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Office]:
    async with opened(connect, monkeypatch, 3600) as found:
        yield found


@asynccontextmanager
async def opened(
    connect: Connect, monkeypatch: pytest.MonkeyPatch, every: float, **options: Any
) -> AsyncIterator[Office]:
    monkeypatch.setattr(personal_alerts, "_LOOK_SECONDS", every)
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP, **options) as (first, other):
        with acting_as(Caller(organisation_id=BETA)):
            assert first.services.alerts_by_organisation is not None
            await first.services.alerts_by_organisation.ours()
        yield Office(first, other, mail)


async def inbox_of(client: Client) -> tuple[list[str], int]:
    reply = await client.post("/api/v1/tools/list_notifications", json={"arguments": {}})
    data = reply.json()["data"]
    return [one["title"] for one in data["notifications"]][::-1], data["unread"]


async def test_two_people_each_get_what_they_chose_of_the_same(office: Office) -> None:
    mira, ravi = await office.person("mira"), await office.person("ravi")
    await office.confirm(mira, address("mira"))
    await office.confirm(ravi, address("ravi"))
    assert (await mira.put(URL, json=choices("price", hidden=("forecast",)))).is_success
    assert (await ravi.put(URL, json=choices("stop", hidden=("price",)))).is_success

    await office.raise_one(PRICE, "A price")
    await office.raise_one(None, "A forecast")
    stop = {"engaged": True, "reason": "Too fast."}
    for _ in range(2):  # stopping again what is stopped is no news
        assert (await office.first.post("/api/v1/paper/kill-switch", json=stop)).is_success
    await office.round()
    await office.round()
    assert office.subjects("mira") == ["A price"]
    assert office.subjects("ravi") == ["Paper trading was stopped"]
    assert "Too fast." in office.mail.to(address("ravi"))[0].get_content()

    assert await inbox_of(mira) == (["A price"], 1)
    assert await inbox_of(ravi) == (["A forecast"], 1)
    assert await inbox_of(office.first) == (["A price", "A forecast"], 2)


async def test_who_changes_nothing_gets_what_they_got_before(office: Office) -> None:
    mira = await office.person("mira")
    shown = (await mira.get(URL)).json()
    assert {k["kind"]: (k["in_app"], k["email"]) for k in shown["kinds"]} == ALL_OFF
    assert (shown["address"], shown["confirmed"]) == (address("mira"), False)
    await office.raise_one(PRICE, "A price")
    await office.raise_one(None, "A forecast")
    await office.round()
    assert office.mail.sent == []
    assert await inbox_of(mira) == (["A price", "A forecast"], 2)


async def test_nothing_goes_to_an_address_that_was_not_confirmed(office: Office) -> None:
    mira = await office.person("mira")
    assert (await mira.put(URL, json=choices("price"))).json()["confirmed"] is False
    await office.raise_one(PRICE, "Before")
    await office.round()
    assert office.mail.sent == []

    assert (await mira.post(f"{URL}/email")).is_success
    code = office.mail.to(address("mira"))[0].get_content().split("in the app: ")[1].split()[0]
    wrong = await mira.post(f"{URL}/email/confirm", json={"code": "0" * 10})
    assert wrong.status_code == 409
    office.now += timedelta(hours=2)
    late = await mira.post(f"{URL}/email/confirm", json={"code": code})
    assert late.status_code == 409, "a code ends after an hour"
    await office.confirm(mira, address("mira"))
    await office.round()
    assert office.mail.sent == [], "what came before is not sent afterwards"

    await office.raise_one(PRICE, "Now")
    users = office.first.services.logins.users
    await users.change("mira", email="new@acme.example")
    await office.round()
    assert office.mail.sent == [], "neither to the old address nor to the new one"
    assert (await mira.get(URL)).json()["confirmed"] is False


async def test_a_code_does_not_confirm_another_address(office: Office) -> None:
    mira = await office.person("mira")
    assert (await mira.post(f"{URL}/email")).is_success
    code = office.mail.sent[0].get_content().split("in the app: ")[1].split()[0]
    await office.first.services.logins.users.change("mira", email="new@acme.example")
    refused = await mira.post(f"{URL}/email/confirm", json={"code": code})
    assert refused.status_code == 409


async def test_quiet_hours_over_midnight_end_in_one_message(office: Office) -> None:
    mira = await office.person("mira")
    await office.confirm(mira, address("mira"))
    quiet = choices("price", "forecast", quiet=("22:00", "07:00"))
    assert (await mira.put(URL, json=quiet)).json()["quiet"] == {"start": "22:00", "end": "07:00"}

    for hours, title in ((10, "Late"), (16, "Early")):  # 22:00 and 04:00 there
        office.now = NOON + timedelta(hours=hours)
        await office.raise_one(PRICE, title)
        await office.round()
    office.now = NOON + timedelta(hours=18, minutes=59)
    await office.round()
    assert office.mail.sent == []
    office.now = NOON + timedelta(hours=19)
    for _ in range(3):
        await office.round()
    assert office.subjects("mira") == ["2 alerts from your quiet hours"]
    text = office.mail.sent[0].get_content()
    assert "23 Dec 2026, 22:00 IST: Late" in text and "24 Dec 2026, 04:00 IST: Early" in text
    await office.raise_one(PRICE, "By day")
    await office.round()
    assert office.subjects("mira")[1:] == ["By day"]


async def test_quiet_hours_follow_a_changed_time_zone(office: Office) -> None:
    mira = await office.person("mira")
    await office.confirm(mira, address("mira"))
    quiet = {"quiet": ("11:00", "13:00")}
    await mira.put(URL, json=choices("price", **quiet))
    await office.raise_one(PRICE, "At noon")
    await office.round()
    assert office.mail.sent == [], "it is noon in India"
    await mira.put(URL, json=choices("price", **quiet, zone="America/New_York"))
    await office.round()  # 01:30 there
    assert office.subjects("mira") == ["At noon"]
    assert "23 Dec 2026, 01:30 EST" in office.mail.sent[0].get_content()
    office.now += timedelta(hours=10)
    await office.raise_one(PRICE, "At noon there")
    await office.round()
    assert len(office.mail.sent) == 1


async def test_a_stop_and_account_warnings_can_not_be_hidden(office: Office) -> None:
    mira = await office.person("mira")
    for kind in ("stop", "account"):
        refused = await mira.put(URL, json=choices(hidden=(kind,)))
        assert refused.status_code == 422
    assert set((await mira.get(URL)).json()["always_in_app"]) == {"stop", "account"}
    everything = tuple(kind for kind in KINDS if kind not in ("stop", "account"))
    assert (await mira.put(URL, json=choices(hidden=everything))).is_success
    await office.raise_one(PRICE, "A price")
    await office.raise_one(LOSS, "The daily loss is near its limit")
    assert (await inbox_of(mira))[0] == ["The daily loss is near its limit"]
    stop = {"engaged": True, "reason": "Too fast."}
    await office.first.post("/api/v1/paper/kill-switch", json=stop)
    trading = (await mira.get("/api/v1/services")).json()["trading"]
    assert (trading["state"], trading["reason"]) == ("HALTED", "Too fast.")


@pytest.mark.parametrize(
    "change",
    [
        {"time_zone": "Mars/Olympus"},
        {"time_zone": "../../etc/passwd"},
        {"quiet": {"start": "22:00", "end": "22:00"}},
        {"quiet": {"start": "24:00", "end": "07:00"}},
        {"kinds": choices()["kinds"][:5]},
        {"kinds": [choices()["kinds"][0]] * 6},
    ],
)
async def test_what_can_not_be_saved(office: Office, change: dict[str, Any]) -> None:
    mira = await office.person("mira")
    assert (await mira.put(URL, json=choices() | change)).status_code == 422


async def test_one_company_never_gets_the_alerts_of_another(office: Office) -> None:
    mira = await office.person("mira")
    await office.confirm(mira, address("mira"))
    await mira.put(URL, json=choices("price", "stop"))
    with acting_as(Caller(organisation_id=BETA)):
        await office.first.services.logins.users.change("asha", email="asha@beta.example")
    await office.confirm(office.other, "asha@beta.example")
    await office.other.put(URL, json=choices("price", "stop", hidden=("news",)))

    await office.raise_one(PRICE, "Of the first")
    await office.raise_one(PRICE, "Of Beta", BETA)
    stop = {"engaged": True, "reason": "Only Beta."}
    assert (await office.other.post("/api/v1/paper/kill-switch", json=stop)).is_success
    await office.round()
    await office.round(BETA)
    assert office.subjects("mira") == ["Of the first"]
    [theirs] = office.mail.to("asha@beta.example")
    assert theirs["Subject"] == "2 alerts" and "Of Beta" in theirs.get_content()
    assert "Of the first" not in theirs.get_content()
    # The same name in the first organisation, and a choice there that Beta's round doesn't see.
    assert (await office.first.get(URL)).json()["confirmed"] is False
    async with office.first.services.sessions() as session:
        with acting_as(Caller()):
            assert await session.scalar(select(func.count()).select_from(AlertChoiceRow)) == 1


async def test_a_mail_server_that_is_away_loses_nothing(office: Office) -> None:
    mira = await office.person("mira")
    await office.confirm(mira, address("mira"))
    await mira.put(URL, json=choices("price"))
    await office.raise_one(PRICE, "A price")
    office.mail.broken = True
    await office.round()
    office.mail.broken = False
    await office.round()
    assert office.mail.sent == [], "not at once"
    office.now += timedelta(minutes=5)
    await office.round()
    await office.round()
    assert office.subjects("mira") == ["A price"]


async def test_removing_a_person_removes_their_choices(office: Office) -> None:
    mira = await office.person("mira")
    await office.confirm(mira, address("mira"))
    await mira.put(URL, json=choices("price", quiet=("11:00", "13:00")))
    await office.raise_one(PRICE, "A price")
    await office.round()
    async with office.first.services.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(AlertMailRow)) == 1
    await office.first.services.logins.users.remove("mira")
    async with office.first.services.sessions() as session:
        for table in (AlertChoiceRow, AlertMailRow):
            assert await session.scalar(select(func.count()).select_from(table)) == 0


async def test_it_needs_an_account_and_a_mail_server(connect: Connect) -> None:
    async with connect() as client:
        assert (await client.get(URL)).status_code == 409
    async with two(connect) as (first, _):
        assert (await first.get(URL)).json()["can_mail"] is False
        assert (await first.post(f"{URL}/email")).status_code == 409


async def test_it_runs_beside_the_companys_alerts(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(connect, monkeypatch, 0.05) as office:
        mira = await office.person("mira")
        await office.confirm(mira, address("mira"))
        await mira.put(URL, json=choices("price"))
        await office.raise_one(PRICE, "A price")

        async def came() -> bool:
            return office.subjects("mira") == ["A price"]

        await until(came)
