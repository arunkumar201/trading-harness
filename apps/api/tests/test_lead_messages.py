"""The evening's leads by e-mail: who gets them, once a day, and what they say."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Any

import pytest
from api_support import LAST_SESSION, Client, Connect
from auth.test_auth_roles import PASSWORD, code, people
from harness.calendar import IST
from harness_analysis.leads import LeadDay
from harness_api.context import Caller, Role, acting_as
from harness_api.db import AuditRow, LeadMessageChoiceRow, OrganisationRow
from harness_api.lead_messages import write
from openid_support import FakeSmtp
from sqlalchemy import select, update
from test_account_mail import SMTP
from test_leads import RELIANCE, a_day
from test_organisations import BETA, two

URL = "/api/v1/lead-messages"
ON = {"on": True, "when_empty": False}
DAY = date(2026, 12, 21)
TRADER = "trader@acme.example"
ADMIN = "admin@acme.example"


def at(time: str, day: date = DAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=IST)


async def look(client: Client, now: datetime) -> int:
    client.services.lead_messages._clock = lambda: now
    return await client.services.lead_messages.look()


async def address(client: Client, name: str, email: str | None) -> None:
    await client.services.logins.users.change(name, email=email)


@asynccontextmanager
async def starting(
    connect: Connect, mail: FakeSmtp, **settings: Any
) -> AsyncIterator[tuple[Client, dict[str, Client]]]:
    """Someone of each role. The trader and the admin have an address."""
    async with connect(harness_password=PASSWORD, mail=mail, **SMTP, **settings) as client:
        who = await people(client)
        await address(client, "a-trader", TRADER)
        await address(client, "a-admin", ADMIN)
        yield client, who


async def test_it_is_off_until_a_person_turns_it_on(connect: Connect) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        assert (await who["trader"].get(URL)).json() == {
            "on": False,
            "when_empty": False,
            "available": True,
            "email": TRADER,
            "last": None,
        }
        await client.services.leads.save(a_day(DAY, RELIANCE))
        assert await look(client, at("18:31")) == 0

        assert (await who["trader"].put(URL, json=ON)).json()["on"] is True
        assert await look(client, at("18:32")) == 1
        (sent,) = mail.sent
        assert sent["To"] == TRADER  # and nobody else in the organisation
        shown = (await who["trader"].get(URL)).json()
        assert shown["last"] == {"day": "2026-12-21", "sent": True}
        assert (await who["admin"].get(URL)).json()["on"] is False


async def test_the_app_sends_it_by_itself(connect: Connect) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        await who["trader"].put(URL, json=ON)
        await client.services.leads.save(a_day(LAST_SESSION, RELIANCE))
    async with connect(harness_password=PASSWORD, mail=mail, **SMTP), asyncio.timeout(10):
        while not mail.sent:  # noqa: ASYNC110 - it looks as it starts, on its own
            await asyncio.sleep(0.02)
    assert [sent["To"] for sent in mail.sent] == [TRADER]


async def test_one_message_a_day_whatever_happens(connect: Connect) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        trader, leads = who["trader"], client.services.leads
        await trader.put(URL, json=ON)
        await leads.save(a_day(DAY, RELIANCE))
        client.services.lead_messages._clock = lambda: at("18:31")
        # Two of the API at one moment, turning it off and on, and another look later.
        look_now = client.services.lead_messages.look
        assert sorted(await asyncio.gather(look_now(), look_now())) == [0, 1]
        await trader.put(URL, json=ON | {"on": False})
        await trader.put(URL, json=ON | {"when_empty": True})
        assert await look(client, at("21:59")) == 0
        assert len(mail.sent) == 1

        next_day = date(2026, 12, 22)
        assert await look(client, at("18:31", next_day)) == 0  # its list isn't there yet
        await leads.save(a_day(next_day, RELIANCE))
        assert await look(client, at("18:32", next_day)) == 1
        await trader.put(URL, json=ON | {"on": False})
        await leads.save(a_day(date(2026, 12, 23), RELIANCE))
        assert await look(client, at("18:32", date(2026, 12, 23))) == 0


async def test_a_message_that_failed_is_not_tried_again(connect: Connect) -> None:
    """The mail server may have taken it before the line broke."""
    mail = FakeSmtp(broken=True)
    async with starting(connect, mail) as (client, who):
        await who["trader"].put(URL, json=ON)
        await client.services.leads.save(a_day(DAY, RELIANCE))
        assert await look(client, at("18:31")) == 0
        mail.broken = False
        assert await look(client, at("18:32")) == 0
        assert mail.sent == []
        shown = (await who["trader"].get(URL)).json()
        assert shown["last"] == {"day": "2026-12-21", "sent": False}


async def test_nothing_is_sent_in_the_quiet_hours(connect: Connect) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        await who["trader"].put(URL, json=ON)
        await client.services.leads.save(a_day(DAY, RELIANCE))
        for late in (at("22:00"), at("23:30"), at("07:00", date(2026, 12, 22))):
            assert await look(client, late) == 0
        assert mail.sent == []
        assert await look(client, at("21:59")) == 1


async def test_a_day_without_a_lead(connect: Connect) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        await who["trader"].put(URL, json=ON)
        await who["admin"].put(URL, json=ON | {"when_empty": True})
        await client.services.leads.save(a_day(DAY))
        assert await look(client, at("18:31")) == 1
        (sent,) = mail.sent
        assert sent["To"] == ADMIN
        assert "No stock leads for 21 December 2026" in sent["Subject"]


async def test_who_may_turn_it_on(connect: Connect) -> None:
    async with starting(connect, FakeSmtp()) as (client, who):
        assert code(await who["viewer"].put(URL, json=ON)) == (403, "forbidden")
        assert (await who["viewer"].get(URL)).json()["available"] is False
        await address(client, "a-trader", None)
        refused = await who["trader"].put(URL, json=ON)
        assert code(refused) == (409, "conflict") and "no e-mail address" in refused.text
        assert (await who["trader"].put(URL, json=ON | {"on": False})).status_code == 200
        assert code(await client.put(URL, json=ON)) == (409, "conflict")  # the owner's password
        assert (await who["admin"].put(URL, json={"on": True})).status_code == 422
        more = ON | {"email": "stranger@else.example"}
        assert (await who["admin"].put(URL, json=more)).status_code == 422


async def test_without_a_mail_server_it_can_not_be_turned_on(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        trader = (await people(client))["trader"]
        await address(client, "a-trader", TRADER)
        refused = await trader.put(URL, json=ON)
        assert code(refused) == (409, "conflict") and "mail server" in refused.text
        assert (await trader.get(URL)).json()["available"] is False


async def test_a_script_can_not_turn_it_on(connect: Connect) -> None:
    async with connect(harness_api_token="script-token") as client:
        client.headers["Authorization"] = "Bearer script-token"
        assert code(await client.put(URL, json=ON)) == (403, "forbidden")


@pytest.mark.parametrize(
    "change",
    [{"disabled": True}, {"role": Role.VIEWER}, {"email": None}, {"password": "a new one, long"}],
)
async def test_someone_who_may_not_read_it_any_more_gets_nothing(
    connect: Connect, change: dict[str, Any]
) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        await who["trader"].put(URL, json=ON)
        if "password" in change:  # which an admin chose
            change = change | {"temporary": True}
        await client.services.logins.users.change("a-trader", **change)
        await client.services.leads.save(a_day(DAY, RELIANCE))
        assert await look(client, at("18:31")) == 0
        assert mail.sent == []


async def test_a_new_address_gets_it_and_the_old_one_nothing(connect: Connect) -> None:
    mail = FakeSmtp()
    async with starting(connect, mail) as (client, who):
        await who["trader"].put(URL, json=ON)
        await address(client, "a-trader", "new@acme.example")
        await client.services.leads.save(a_day(DAY, RELIANCE))
        assert await look(client, at("18:31")) == 1
        assert [sent["To"] for sent in mail.sent] == ["new@acme.example"]


async def test_the_choice_goes_with_the_person(connect: Connect) -> None:
    async with starting(connect, FakeSmtp()) as (client, who):
        await who["trader"].put(URL, json=ON)
        assert (await who["admin"].delete("/api/v1/users/a-trader")).is_success
        async with client.services.sessions() as session:
            assert (await session.scalars(select(LeadMessageChoiceRow))).all() == []


async def test_each_organisation_sees_and_gets_its_own(connect: Connect) -> None:
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (first, other):
        services = first.services
        await address(first, "asha", "asha@first.example")
        with acting_as(Caller(organisation_id=BETA)):
            await address(first, "asha", "asha@beta.example")
        await other.put(URL, json=ON)
        # Nothing of it shows on the other side, in the setting or in the activity log.
        assert (await first.get(URL)).json() == {
            "on": False,
            "when_empty": False,
            "available": True,
            "email": "asha@first.example",
            "last": None,
        }
        async with services.sessions() as session:
            assert (await session.scalars(select(LeadMessageChoiceRow))).all() == []
            actions = await session.scalars(select(AuditRow.action))
            assert "lead_messages.change" not in actions.all()

        await services.leads.save(a_day(DAY, RELIANCE))
        assert await look(first, at("18:31")) == 1
        assert [sent["To"] for sent in mail.sent] == ["asha@beta.example"]

        await first.put(URL, json=ON)
        async with services.sessions.begin() as session:
            await session.execute(
                update(OrganisationRow)
                .where(OrganisationRow.id == BETA)
                .values(suspended_at=at("08:00"))
            )
        next_day = date(2026, 12, 22)
        await services.leads.save(a_day(next_day, RELIANCE))
        assert await look(first, at("18:31", next_day)) == 1
        assert mail.sent[-1]["To"] == "asha@first.example"


async def test_the_log_does_not_say_the_address(connect: Connect) -> None:
    async with starting(connect, FakeSmtp()) as (client, who):
        await who["trader"].put(URL, json=ON)
        async with client.services.sessions() as session:
            row = await session.scalar(
                select(AuditRow).where(AuditRow.action == "lead_messages.change")
            )
        assert row is not None
        assert json.loads(row.after or "") == {"enabled": True, "when_empty": False}
        assert TRADER not in f"{row.target} {row.before} {row.after}"


def test_a_sample_list_says_so_first() -> None:
    subject, text = write(a_day(DAY, RELIANCE), "https://trade.example")
    assert subject == "SAMPLE: 1 stock lead for 21 December 2026"
    assert text.startswith("SAMPLE: these leads come from made-up prices.")
    for said in (
        "1. RELIANCE, close 100.50",
        "For: Closed over its 20-day high.",
        "Against: It has risen for five days.",
        "Wrong if it falls under 95",
        "not an order or advice",
        "https://trade.example",
    ):
        assert said in text

    real = LeadDay(day=DAY, synthetic=False, leads=(RELIANCE,), issues=("No news was\nloaded.",))
    subject, text = write(real)
    assert "SAMPLE" not in subject + text
    assert "Monday, 21 December 2026" in text
    assert "Note: No news was loaded." in text


def test_a_long_list_ends_with_whole_leads() -> None:
    long = ("A very long reason. " * 40,) * 3
    leads = [
        RELIANCE.model_copy(
            update={"rank": rank, "instrument_id": f"NSE:STOCK{rank}", "reasons": long}
        )
        for rank in range(1, 11)
    ]
    _, text = write(LeadDay(day=DAY, synthetic=True, leads=tuple(leads), issues=long))
    assert len(text) < 4000  # where Mail would cut it off
    shown = sum(f"{rank}. STOCK{rank}," in text for rank in range(1, 11))
    assert 0 < shown < 10
    assert text.count("Wrong if it falls under") == shown
    assert f"{10 - shown} more in the app." in text
