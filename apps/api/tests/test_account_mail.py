"""E-mail about people's own logins, and what the app does without a mail server."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.context import Role
from harness_api.db import InvitationRow
from harness_api.settings import Settings
from harness_monitoring.notify.settings import NotifySettings
from openid_support import FakeSmtp, secret_in
from pydantic import ValidationError
from sqlalchemy import select, text, update
from test_organisations import OTHER_PASSWORD, OWN, PASSWORD, SETTINGS, sign_in, two

SMTP: dict[str, Any] = {
    "smtp_host": "mail.example",
    "smtp_username": "user",
    "smtp_password": "mail-secret",
    "smtp_from": "app@trade.example",
    "public_url": "https://trade.example",
}
FORGOT = "/api/v1/session/forgot"
RAVI = "ravi@acme.example"


async def with_ravi(client: Client, **more: Any) -> None:
    await client.services.logins.users.add("ravi", Role.TRADER, OTHER_PASSWORD, email=RAVI, **more)


async def forgot(client: Client, who: str, organisation: str | None = None) -> Any:
    other = client_for(client)
    body = {"who": who} | ({"organisation": organisation} if organisation else {})
    return await other.post(FORGOT, json=body, headers=OWN)


async def settle(client: Client) -> None:
    """Until what was left for later is done."""
    while client.services.mail._waiting:
        await asyncio.gather(*client.services.mail._waiting)


@pytest.mark.parametrize("missing", ["smtp_username", "smtp_password", "smtp_from", "public_url"])
def test_the_settings_must_be_complete(missing: str) -> None:
    with pytest.raises(ValidationError, match=missing.upper()):
        Settings(**{**SMTP, missing: None})


@pytest.mark.parametrize(
    "url", ["http://trade.example", "https://a@trade.example", "https://trade.example/app", "x"]
)
def test_where_links_may_lead(url: str) -> None:
    with pytest.raises(ValidationError, match="PUBLIC_URL"):
        Settings(public_url=url)
    assert Settings(public_url="http://localhost:3100/").public_url == "http://localhost:3100"


async def test_without_a_mail_server_the_link_is_shown(connect: Connect) -> None:
    async with two(connect) as (first, _):  # and any e-mail would fail this test
        body = {"role": "viewer", "email": "mira@acme.example"}
        made = (await first.post("/api/v1/invitations", json=body)).json()
        assert made["secret"] and made["sent_to"] is None and made["mail_failed"] is False
        await with_ravi(first)
        assert (await first.post("/api/v1/users/ravi/link")).json()["secret"]
        assert (await forgot(first, "ravi")).status_code == 409
        joined = {"secret": made["secret"], "name": "mira", "password": PASSWORD}
        assert (await client_for(first).post("/api/v1/join", json=joined)).status_code == 200
        users = (await first.get("/api/v1/users")).json()["users"]
        assert {u["name"]: u["email"] for u in users} == {
            "asha": None,
            "mira": "mira@acme.example",
            "ravi": RAVI,
        }


async def test_an_invitation_goes_by_mail_and_is_shown_to_nobody(connect: Connect) -> None:
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (_, other):
        body = {"role": "trader", "email": "Mira@acme.example"}
        made = (await other.post("/api/v1/invitations", json=body)).json()
        assert (made["secret"], made["sent_to"]) == (None, "mira@acme.example")
        [message] = mail.to("mira@acme.example")
        assert "Beta" in message["Subject"]
        joined = {"secret": secret_in(message), "name": "mira", "password": PASSWORD}
        assert (await client_for(other).post("/api/v1/join", json=joined)).status_code == 200
        assert await sign_in(client_for(other), "mira", PASSWORD, "beta") == 204


async def test_a_mail_that_fails_leaves_the_link_with_the_admin(connect: Connect) -> None:
    async with two(connect, mail=FakeSmtp(broken=True), **SMTP) as (first, _):
        body = {"role": "viewer", "email": "mira@acme.example"}
        made = (await first.post("/api/v1/invitations", json=body)).json()
        assert made["secret"] and made["mail_failed"] is True and made["sent_to"] is None


async def test_a_forgotten_password(connect: Connect) -> None:
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (first, _):
        await with_ravi(first)
        for who in ("ravi", "RAVI@acme.example"):
            assert (await forgot(first, who)).status_code == 204
            await settle(first)
        older, newest = [secret_in(m) for m in mail.to(RAVI)]
        ravi = client_for(first)
        assert await sign_in(ravi, "ravi", OTHER_PASSWORD) == 204
        for secret, status in ((older, 404), (newest, 200), (newest, 404)):
            body = {"secret": secret, "password": PASSWORD}
            answer = await client_for(first).post("/api/v1/join", json=body)
            assert answer.status_code == status
        assert (await ravi.get("/api/v1/paper/account")).status_code == 401
        assert await sign_in(ravi, "ravi") == 204
        await settle(first)
        subjects = [str(m["Subject"]) for m in mail.to(RAVI)]
        assert any("was changed" in subject for subject in subjects)


async def test_the_answer_never_says_whether_there_is_an_account(connect: Connect) -> None:
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (first, _):
        await with_ravi(first)
        await first.services.logins.users.add("off", Role.VIEWER, PASSWORD, email="off@a.example")
        await first.services.logins.users.change("off", disabled=True)
        await first.services.logins.users.change("asha", email="asha@acme.example")
        await first.services.logins.users.set_operator("asha", True)
        answers = [
            await forgot(first, who, where)
            for who, where in (
                ("ravi", None),
                ("nobody", None),
                ("off", None),
                ("asha", None),  # runs the server, so she gets a new password there
                ("ravi", "beta"),
                ("ravi", "no-such"),
            )
        ]
        assert {(a.status_code, a.content) for a in answers[:5]} == {(204, b"")}
        await settle(first)
        assert [m["To"] for m in mail.sent] == [RAVI]


async def test_asking_too_often(connect: Connect) -> None:
    mail = FakeSmtp()
    options = {**SETTINGS, "login_attempts_per_client": 5, "login_attempts_per_name": 10}
    async with connect(mail=mail, **options, **SMTP) as client:
        await client.services.logins.users.add("asha", Role.ADMIN, PASSWORD)
        await with_ravi(client)
        found = []
        for _ in range(6):
            found.append((await forgot(client, "ravi")).status_code)
            await settle(client)
        assert found == [204] * 5 + [429]
        assert len(mail.sent) == 3  # an hour, however many addresses ask
        unknown = client_for(client, address="10.9.9.9")
        found = [
            (await unknown.post(FORGOT, json={"who": "nobody"}, headers=OWN)).status_code
            for _ in range(6)
        ]
        assert found == [204] * 5 + [429]
        # It took none of anybody's tries to sign in.
        assert await sign_in(client_for(client), "ravi", OTHER_PASSWORD) == 204


async def test_a_link_for_a_forgotten_password_lasts_an_hour(connect: Connect) -> None:
    async with two(connect, mail=FakeSmtp(), **SMTP) as (first, _):
        await with_ravi(first)
        await forgot(first, "ravi")
        await settle(first)
        async with first.services.sessions() as session:
            row = await session.scalar(select(InvitationRow))
        assert row is not None and row.expires_at - row.created_at == timedelta(hours=1)


async def test_a_new_address_ends_the_links_to_the_old_one(connect: Connect) -> None:
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (first, _):
        await with_ravi(first)
        await first.post("/api/v1/users/ravi/link")
        secret = secret_in(mail.to(RAVI)[0])
        changed = await first.patch("/api/v1/users/ravi", json={"email": "r2@acme.example"})
        assert changed.json()["email"] == "r2@acme.example"
        body = {"secret": secret, "password": PASSWORD}
        assert (await client_for(first).post("/api/v1/join", json=body)).status_code == 404
        await settle(first)
        assert "address" in str(mail.to(RAVI)[-1]["Subject"])
        taken = await first.patch("/api/v1/users/asha", json={"email": "r2@acme.example"})
        assert taken.status_code == 409 and "e-mail" in taken.json()["error"]["message"]


async def test_a_notice_of_a_sign_in_from_somewhere_new(connect: Connect) -> None:
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (first, _):
        await with_ravi(first)
        ravi = client_for(first)
        for _ in range(2):  # the second one is where they are signed in already
            assert await sign_in(ravi, "ravi", OTHER_PASSWORD) == 204
        elsewhere = client_for(first, address="203.0.113.9")
        assert await sign_in(elsewhere, "ravi", OTHER_PASSWORD) == 204
        await settle(first)
        texts = [m.get_content() for m in mail.to(RAVI)]
        assert len(texts) == 2 and "203.0.113.9" in texts[1]


async def test_no_address_and_no_secret_in_the_logs(
    connect: Connect, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    mail = FakeSmtp()
    async with two(connect, mail=mail, **SMTP) as (first, _):
        await with_ravi(first)
        await forgot(first, RAVI)
        await settle(first)
        secret = secret_in(mail.to(RAVI)[0])
        async with first.services.engine.connect() as connection:
            log = str((await connection.execute(text("SELECT * FROM audit_log"))).all())
            kept = str((await connection.execute(text("SELECT * FROM invitations"))).all())
        assert RAVI not in log and secret not in log + kept
    shown = capsys.readouterr()
    for each in (RAVI, secret, "mail-secret"):
        assert each not in shown.out + shown.err + caplog.text


async def test_an_admin_cant_send_junk_with_it(connect: Connect) -> None:
    async with two(connect, mail=FakeSmtp(), **SMTP) as (first, _):
        made = await first.post("/api/v1/invitations", json={"role": "viewer"})
        async with first.services.sessions.begin() as session:
            row = await session.get(InvitationRow, made.json()["id"])
            assert row is not None
            for number in range(100):
                session.add(
                    InvitationRow(
                        id=f"{number:032}",
                        secret_hash=f"{number:064}",
                        role="viewer",
                        made_by="session:asha:1",
                        created_at=datetime.now(UTC),
                        expires_at=row.expires_at,
                    )
                )
        body = {"role": "viewer", "email": "mira@acme.example"}
        assert (await first.post("/api/v1/invitations", json=body)).status_code == 429
        async with first.services.sessions.begin() as session:
            old = datetime.now(UTC) - timedelta(hours=2)
            await session.execute(update(InvitationRow).values(created_at=old))
        assert (await first.post("/api/v1/invitations", json=body)).status_code == 201


async def test_a_second_invitation_to_an_address_ends_the_first(connect: Connect) -> None:
    async with two(connect) as (first, _):
        body = {"role": "viewer", "email": "mira@acme.example"}
        older, newer = [
            (await first.post("/api/v1/invitations", json=body)).json()["secret"] for _ in range(2)
        ]
        other = client_for(first)
        assert (await other.post("/api/v1/join/look", json={"secret": older})).status_code == 404
        assert (await other.post("/api/v1/join/look", json={"secret": newer})).status_code == 200
        assert len((await first.get("/api/v1/invitations")).json()["invitations"]) == 1


def test_alerts_use_the_mail_server_of_the_sign_ins_unless_they_have_their_own() -> None:
    assert not Settings().alert_mail.enabled
    shared = Settings(**SMTP).alert_mail
    assert (shared.enabled, shared.host, shared.from_address) == (
        True,
        "mail.example",
        "app@trade.example",
    )
    own = NotifySettings.from_env(
        {"HARNESS_NOTIFY_EMAIL_ENABLED": "true", "HARNESS_NOTIFY_EMAIL_HOST": "alerts.example"}
    )
    assert Settings(**SMTP, notify=own).alert_mail.host == "alerts.example"
