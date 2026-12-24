"""Company sign-in: whom a provider's answer lets in, and every way in which it must not."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import Client, Connect, client_for
from cryptography.hazmat.primitives.asymmetric import rsa
from harness_api.auth import two_step
from harness_api.auth.openid import check
from harness_api.context import Role
from harness_api.db import CompanyIdentityRow, CompanyLoginRow, CompanyLoginStepRow, UserRow
from harness_api.outbound import PublicWeb, Unreachable, is_web_address
from harness_api.settings import Settings
from openid_support import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeProvider, FakeSmtp
from pydantic import ValidationError
from sqlalchemy import select, text, update
from test_organisations import BETA, OWN, PASSWORD, SETTINGS, sign_in, two

COMPANY = "/api/v1/company-sign-in"
START = "/api/v1/session/company"
FINISH = "/api/v1/session/company/finish"
KEY = "k" * 32
OPTIONS: dict[str, Any] = {
    "company_sign_in": True,
    "public_url": "https://trade.example",
    "two_step_secret": KEY,
}
SETUP: dict[str, Any] = {
    "issuer": ISSUER,
    "client_id": CLIENT_ID,
    "client_secret": CLIENT_SECRET,
    "label": "Acme",
    "domains": ["acme.example"],
}


@asynccontextmanager
async def acme(
    connect: Connect, provider: FakeProvider, setup: dict[str, Any] | None = None, **options: Any
) -> AsyncIterator[Client]:
    """An admin called asha, a trader called ravi, and the provider set up."""
    async with connect(company=provider, **SETTINGS, **OPTIONS, **options) as client:
        users = client.services.logins.users
        await users.add("asha", Role.ADMIN, PASSWORD, email="asha@acme.example")
        await users.add("ravi", Role.TRADER, PASSWORD, email="ravi@acme.example")
        client.headers.update(OWN)
        assert await sign_in(client, "asha") == 204
        saved = await client.post(COMPANY, json=SETUP | (setup or {}))
        assert saved.status_code == 200, saved.text
        yield client


def browser(client: Client) -> Client:
    other = client_for(client)
    other.headers.update(OWN)
    return other


async def start(person: Client, **body: Any) -> str:
    answer = await person.post(START, json=body)
    assert answer.status_code == 200, answer.text
    return str(answer.json()["url"])


async def come_back(
    person: Client, provider: FakeProvider, start_with: dict[str, Any] | None = None, **who: Any
) -> httpx.Response:
    back = provider.visit(await start(person, **(start_with or {})), **who)
    return await person.post(FINISH, json={"organisation": "default", **back})


async def who_is(person: Client) -> dict[str, Any]:
    return dict((await person.get("/api/v1/session")).json())


def refused(answer: httpx.Response) -> bool:
    return answer.status_code == 403 and "harness_session" not in answer.cookies


# --- the settings -----------------------------------------------------------------------------


async def test_it_is_off_unless_the_server_and_the_admin_turn_it_on(connect: Connect) -> None:
    async with connect(**SETTINGS) as client:
        client.headers.update(OWN)
        assert await sign_in(client, None) == 204
        view = (await client.get(COMPANY)).json()
        assert view == {"available": False, "redirect_uri": None, "settings": None}
        assert (await client.post(COMPANY, json=SETUP)).status_code == 409
        ways = await client.get("/api/v1/session/ways")
        assert ways.json() == {"forgot_password": False, "company": None}
        assert (await client.post(START, json={})).status_code == 404


@pytest.mark.parametrize("missing", ["public_url", "two_step_secret"])
def test_it_needs_an_address_and_a_key_for_the_secrets(missing: str) -> None:
    with pytest.raises(ValidationError, match=missing.upper()):
        Settings(**{**OPTIONS, missing: None})


async def test_the_secret_is_encrypted_and_never_comes_back(connect: Connect) -> None:
    async with acme(connect, FakeProvider()) as client:
        view = await client.get(COMPANY)
        assert view.json()["settings"]["has_secret"] is True
        assert view.json()["redirect_uri"] == "https://trade.example/o/default/company"
        assert CLIENT_SECRET not in view.text
        async with client.services.sessions() as session:
            assert CLIENT_SECRET not in str(await session.scalar(select(CompanyLoginRow))) + str(
                await session.scalar(select(CompanyLoginRow.sealed_secret))
            )
            log = await session.execute(text("SELECT * FROM audit_log"))
            assert CLIENT_SECRET not in str(log.all())


async def test_a_saved_secret_goes_to_no_other_provider(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        keep = {**SETUP, "client_secret": None}
        assert (await client.post(COMPANY, json=keep)).status_code == 200
        provider.about = {"issuer": f"{ISSUER}/other"}
        moved = await client.post(COMPANY, json={**keep, "issuer": f"{ISSUER}/other"})
        assert moved.status_code == 422
        renamed = await client.post(COMPANY, json={**keep, "client_id": "another"})
        assert renamed.status_code == 422


@pytest.mark.parametrize(
    "wrong",
    [
        {"issuer": "http://login.example"},
        {"issuer": "https://login.example:8443"},
        {"issuer": "https://name@login.example"},
        {"issuer": "https://127.0.0.1"},
        {"issuer": "https://elsewhere.example"},
        {"new_role": "admin"},
        {"new_role": "viewer", "domains": []},
        {"domains": ["not a domain"]},
    ],
)
async def test_settings_that_are_refused(connect: Connect, wrong: dict[str, Any]) -> None:
    async with acme(connect, FakeProvider()) as client:
        assert (await client.post(COMPANY, json={**SETUP, **wrong})).status_code == 422
        assert (await client.get(COMPANY)).json()["settings"]["issuer"] == ISSUER


async def test_a_provider_that_calls_itself_something_else(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        for about in ({"issuer": "https://evil.example"}, {"token_endpoint": "http://10.0.0.1/"}):
            provider.about = about
            assert (await client.post(COMPANY, json=SETUP)).status_code == 422


async def test_only_an_admin_with_a_recent_sign_in_sets_it_up(connect: Connect) -> None:
    async with acme(connect, FakeProvider()) as client:
        ravi = browser(client)
        assert await sign_in(ravi, "ravi") == 204
        for method in ("GET", "POST", "DELETE"):
            body = SETUP if method == "POST" else None
            assert (await ravi.request(method, COMPANY, json=body)).status_code == 403


# --- signing in -------------------------------------------------------------------------------


async def test_the_address_goes_to_the_account_with_it(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        ravi = browser(client)
        answer = await come_back(ravi, provider)
        assert answer.status_code == 204, answer.text
        cookies = answer.headers.get_list("set-cookie")
        assert all("httponly" in c.lower() and "samesite=strict" in c.lower() for c in cookies)
        found = await who_is(ravi)
        assert (found["name"], found["role"], found["company"]) == ("ravi", "trader", True)
        # From now on it is the identity that counts, whatever the address becomes.
        again = browser(client)
        moved = await come_back(again, provider, email="r.new@acme.example", email_verified=None)
        assert moved.status_code == 204
        assert (await who_is(again))["name"] == "ravi"


async def test_an_answer_works_once_and_only_in_its_own_browser(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        ravi, thief = browser(client), browser(client)
        back = {"organisation": "default", **provider.visit(await start(ravi))}
        assert (await thief.post(FINISH, json=back)).status_code == 401
        await start(thief)  # now with a ticket, but of another sign-in
        assert (await thief.post(FINISH, json=back)).status_code == 401
        assert (await ravi.post(FINISH, json=back)).status_code == 204
        assert (await ravi.post(FINISH, json=back)).status_code == 401


async def test_a_wrong_state_uses_the_ticket_up(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        ravi = browser(client)
        back = {"organisation": "default", **provider.visit(await start(ravi))}
        assert (await ravi.post(FINISH, json={**back, "state": "x" * 43})).status_code == 401
        assert (await ravi.post(FINISH, json=back)).status_code == 401


async def test_a_sign_in_that_takes_too_long(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        ravi = browser(client)
        back = {"organisation": "default", **provider.visit(await start(ravi))}
        async with client.services.sessions.begin() as session:
            past = datetime.now(UTC) - timedelta(seconds=1)
            await session.execute(update(CompanyLoginStepRow).values(expires_at=past))
        assert (await ravi.post(FINISH, json=back)).status_code == 401


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://evil.example"},
        {"aud": "another-app"},
        {"aud": [CLIENT_ID, "another-app"]},
        {"aud": [CLIENT_ID, "another-app"], "azp": "another-app"},
        {"azp": "another-app"},
        {"nonce": "of another sign-in"},
        {"nonce": None},
        {"exp": 1_700_000_000},
        {"exp": None},
        {"iat": None},
        {"sub": None},
        {"sub": ""},
        {"auth_time": 1_700_000_000},
        {"email_verified": False},
        {"email_verified": None},
        {"email": None},
        {"email": "ravi@evil.example"},
        {"email": "nobody@acme.example"},
    ],
)
async def test_tokens_that_let_nobody_in(connect: Connect, claims: dict[str, Any]) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        provider.claims = claims
        assert refused(await come_back(browser(client), provider))
        async with client.services.sessions() as session:
            assert (await session.scalars(select(CompanyIdentityRow))).all() == []


@pytest.mark.parametrize("forged", ["another key", "client secret", "none", "short key"])
async def test_signatures_that_are_not_the_providers(connect: Connect, forged: str) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        if forged == "another key":
            provider.signs_with = FakeProvider().key
        elif forged == "short key":
            provider.key = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # noqa: S505 (it has to be refused)
        elif forged == "client secret":
            provider.algorithm, provider.signs_with = "HS256", CLIENT_SECRET.ljust(40, "x")
        else:
            provider.algorithm = "none"
        assert refused(await come_back(browser(client), provider))


def test_a_key_that_doesnt_fit_the_token() -> None:
    with pytest.raises(Exception, match="didn't pass our checks"):
        check("a.b.c", {"keys": []}, ISSUER, CLIENT_ID, "n")


async def test_the_answer_of_another_provider(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        for issuer in ("https://evil.example", None):
            ravi = browser(client)
            back = {**provider.visit(await start(ravi)), "iss": issuer}
            assert refused(await ravi.post(FINISH, json={"organisation": "default", **back}))
        assert "/token" not in provider.asked


# --- who it is here ---------------------------------------------------------------------------


async def test_someone_new_starts_as_the_admin_said_and_never_as_an_admin(
    connect: Connect,
) -> None:
    provider = FakeProvider()
    async with acme(connect, provider, {"new_role": "viewer"}) as client:
        mira = browser(client)
        who = {"sub": "m", "email": "Mira.K@acme.example", "preferred_username": "asha"}
        who |= {"role": "admin", "groups": ["admin"]}
        assert (await come_back(mira, provider, **who)).status_code == 204
        found = await who_is(mira)
        assert (found["name"], found["role"]) == ("asha-2", "viewer")
        # Nobody from another domain, whatever the provider says of them.
        other = {"sub": "x", "email": "eve@evil.example"}
        assert refused(await come_back(browser(client), provider, **other))
        async with client.services.sessions() as session:
            row = await session.scalar(select(UserRow).where(UserRow.name == "asha-2"))
        assert row is not None and row.email == "mira.k@acme.example"


async def test_the_database_refuses_new_admins_too(connect: Connect) -> None:
    async with acme(connect, FakeProvider()) as client:
        with pytest.raises(Exception, match="ck_company_login_new_role"):
            async with client.services.sessions.begin() as session:
                await session.execute(update(CompanyLoginRow).values(new_role="admin"))


async def test_an_account_is_one_persons(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        assert (await come_back(browser(client), provider)).status_code == 204
        # The address went to somebody else at the company.
        assert refused(await come_back(browser(client), provider, sub="ravi-2"))


async def test_an_account_that_is_off_stays_off(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        await client.services.logins.users.change("ravi", disabled=True)
        answer = await come_back(browser(client), provider)
        assert (answer.status_code, answer.json()["error"]["code"]) == (403, "account_off")


async def test_whoever_runs_the_server_doesnt_come_in_this_way(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        await client.services.logins.users.set_operator("asha", True)
        person = {"sub": "a", "email": "asha@acme.example"}
        assert refused(await come_back(browser(client), provider, **person))


async def test_two_step_sign_in_is_still_asked_for(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        secret, seal = two_step.new_secret(), client.services.logins.seal
        async with client.services.sessions.begin() as session:
            user = await session.scalar(select(UserRow).where(UserRow.name == "ravi"))
            assert user is not None
            values = {
                "totp_secret": seal.close(secret, user.id),
                "totp_enabled_at": user.created_at,
            }
            await session.execute(update(UserRow).where(UserRow.id == user.id).values(values))
        ravi = browser(client)
        answer = await come_back(ravi, provider)
        assert (answer.status_code, answer.json()) == (202, {"next": "code"})
        assert (await ravi.get("/api/v1/paper/account")).status_code == 401
        code = two_step.code_at(secret, int(time.time()) // 30)
        assert (await ravi.post("/api/v1/session/code", json={"code": code})).status_code == 204
        assert (await who_is(ravi))["company"] is True


async def test_a_temporary_password_is_not_in_the_way(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        await client.services.logins.users.change("ravi", password=PASSWORD, temporary=True)
        ravi = browser(client)
        assert (await come_back(ravi, provider)).status_code == 204
        assert (await who_is(ravi))["role"] == "trader"
        assert await sign_in(ravi, "ravi") == 204
        assert (await who_is(ravi))["next"] == "change_password"


async def test_passwords_work_while_the_provider_is_down(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        provider.down = True
        client.services.company._openid._found.clear()
        assert (await browser(client).post(START, json={})).status_code == 503
        assert await sign_in(browser(client), "asha") == 204


# --- a recent sign-in -------------------------------------------------------------------------


async def test_an_old_session_at_the_provider_is_no_recent_sign_in(connect: Connect) -> None:
    provider = FakeProvider()
    person = {"sub": "a", "email": "asha@acme.example"}
    invite = ("/api/v1/invitations", {"role": "viewer"})
    async with acme(connect, provider) as client:
        for auth_time in (int(time.time()) - 3600, None):
            asha = browser(client)
            assert (
                await come_back(asha, provider, **person, auth_time=auth_time)
            ).status_code == 204
            answer = await asha.post(invite[0], json=invite[1])
            assert answer.json()["error"]["code"] == "fresh_login_required"
            url = await start(asha, again=True)
            assert "max_age=0" in url and "prompt=login" in url
            # It let them through without asking, or doesn't say.
            stale = await come_back(asha, provider, {"again": True}, **person, auth_time=auth_time)
            assert refused(stale)
        assert (await come_back(asha, provider, {"again": True}, **person)).status_code == 204
        assert (await asha.post(invite[0], json=invite[1])).status_code == 201


# --- organisations ----------------------------------------------------------------------------


async def test_each_organisation_has_its_own_provider_and_people(connect: Connect) -> None:
    provider = FakeProvider()
    async with two(connect, company=provider, **OPTIONS) as (first, other):
        assert (await other.post(COMPANY, json={**SETUP, "new_role": "viewer"})).status_code == 200
        assert (await first.get(COMPANY)).json()["settings"] is None
        ways = "/api/v1/session/ways"
        assert (await first.get(ways)).json()["company"] is None
        assert (await first.get(f"{ways}?organisation=beta")).json()["company"] == "Acme"
        assert (await first.get(f"{ways}?organisation=nobody")).json()["company"] is None
        ravi = browser(first)
        back = provider.visit(await start(ravi, organisation="beta"))
        # Not at the page of another organisation.
        elsewhere = await ravi.post(FINISH, json={"organisation": "default", **back})
        assert elsewhere.status_code in (403, 404)
        back = provider.visit(await start(ravi, organisation="beta"))
        assert (await ravi.post(FINISH, json={"organisation": "beta", **back})).status_code == 204
        assert (await who_is(ravi))["organisation"]["slug"] == "beta"
        assert [u["name"] for u in (await first.get("/api/v1/users")).json()["users"]] == ["asha"]
        async with first.services.sessions() as session:
            rows = await session.execute(text("SELECT organisation_id FROM company_identities"))
            assert rows.scalars().all() == [BETA]


async def test_removing_it_lets_nobody_in_that_way(connect: Connect) -> None:
    provider = FakeProvider()
    async with acme(connect, provider) as client:
        ravi = browser(client)
        back = provider.visit(await start(ravi))
        assert (await client.delete(COMPANY)).status_code == 204
        answer = await ravi.post(FINISH, json={"organisation": "default", **back})
        assert answer.status_code == 401
        assert (await ravi.post(START, json={})).status_code == 404
        assert await sign_in(ravi, "ravi") == 204


# --- addresses that an admin typed in ---------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://login.example",
        "https://login.example:22",
        "https://a@login.example",
        "https://login.example/#x",
        "https://login example",
        "ftp://login.example",
        "https://",
        "javascript:alert(1)",
        "https://login.example\\@127.0.0.1",
    ],
)
def test_addresses_that_are_never_asked(url: str) -> None:
    assert not is_web_address(url)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "169.254.169.254",
        "192.168.1.1",
        "100.64.0.1",
        "::1",
        "fd00::1",
        "::ffff:10.0.0.1",
        "2002:a00:1::1",
        "0.0.0.0",  # noqa: S104 - an address to refuse
    ],
)
async def test_a_name_that_leads_into_our_network(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    """Also when only one of its addresses does."""
    opened: list[str] = []

    async def connect_tcp(_: object, host: str, *__: Any, **___: Any) -> None:
        opened.append(host)
        raise AssertionError

    monkeypatch.setattr("httpcore.AnyIOBackend.connect_tcp", connect_tcp)
    monkeypatch.setattr(
        "harness_api.outbound.system_resolve", lambda host, port: ["93.184.216.34", address]
    )
    web = PublicWeb()
    with pytest.raises(Unreachable):
        await web.json("https://login.example/x")
    await web.close()
    assert opened == []


async def test_redirects_and_long_answers_are_refused() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/moved":
            return httpx.Response(302, headers={"Location": "https://10.0.0.1/"}, json={"a": 1})
        return httpx.Response(200, content=b'{"a":"' + b"x" * (2 * 1024 * 1024) + b'"}')

    web = PublicWeb(httpx.MockTransport(answer))
    assert (await web.json("https://login.example/moved"))[0] == 302
    with pytest.raises(Unreachable):
        await web.json("https://login.example/long")
    await web.close()


async def test_starting_again_and_again_is_limited(connect: Connect) -> None:
    async with acme(connect, FakeProvider()) as client:
        ravi = browser(client)
        found = [(await ravi.post(START, json={})).status_code for _ in range(31)]
        assert found == [200] * 30 + [429]


async def test_a_notice_of_the_sign_in(connect: Connect) -> None:
    provider, mail = FakeProvider(), FakeSmtp()
    smtp = {"smtp_host": "mail.example", "smtp_username": "u", "smtp_password": "p" * 8}
    async with acme(connect, provider, mail=mail, **smtp, smtp_from="app@trade.example") as client:
        assert (await come_back(browser(client), provider)).status_code == 204
    assert [m["Subject"] for m in mail.to("ravi@acme.example")] == [
        "New sign-in to Trading harness"
    ]
