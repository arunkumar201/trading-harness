"""Two-step sign-in, temporary passwords, a person's own sessions, and what an admin can undo."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import Client, Connect, client_for
from harness_api.auth import __main__ as command
from harness_api.auth import two_step
from harness_api.auth.passwords import weakness
from harness_api.db import (
    AuditRow,
    LoginSessionRow,
    LoginStepRow,
    RecoveryCodeRow,
    UserRow,
    downgrade,
    migrate,
)
from harness_api.http import ApiError
from harness_api.settings import Settings
from pydantic import SecretStr
from sqlalchemy import select, text, update

PASSWORD = "correct horse battery"
OTHER = "another long password"
OWN = {"Origin": "http://localhost"}
SESSION = "/api/v1/session"
CODE = "/api/v1/session/code"
USERS = "/api/v1/users"
MINE = "/api/v1/account"
DATA = "/api/v1/paper/account"


def code(reply: httpx.Response) -> tuple[int, str]:
    return reply.status_code, reply.json()["error"]["code"]


async def sign_in(client: Client, name: str | None, password: str = PASSWORD) -> httpx.Response:
    client.headers.update(OWN)
    return await client.post(SESSION, json={"name": name, "password": password})


async def add(admin: Client, name: str, role: str = "trader", **extra: Any) -> httpx.Response:
    person = {"name": name, "role": role, "password": PASSWORD, "temporary": False, **extra}
    reply = await admin.post(USERS, json=person)
    assert reply.status_code == 201, reply.text
    return reply


async def start(client: Client) -> None:
    """The owner, signed in, with the first admin made. That one must be an admin."""
    assert (await sign_in(client, None)).status_code == 204
    await add(client, "root", "admin")


async def person(client: Client, name: str, role: str = "trader", **extra: Any) -> Client:
    """Someone with an account, signed in on a computer of their own."""
    await add(client, name, role, **extra)
    theirs = client_for(client)
    assert (await sign_in(theirs, name)).status_code == 204
    return theirs


class Clock:
    """Moves the authenticator app and the server on together, since a code works only once."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = time.time()
        monkeypatch.setattr(two_step.time, "time", lambda: self.now)

    def code(self, secret: str) -> str:
        self.now += 60
        return two_step.code_at(secret, int(self.now) // 30)


async def turn_on(client: Client, clock: Clock) -> tuple[str, list[str]]:
    setup = (await client.post(f"{MINE}/two-step")).json()
    reply = await client.post(
        f"{MINE}/two-step/confirm", json={"code": clock.code(setup["secret"])}
    )
    assert reply.status_code == 200, reply.text
    return setup["secret"], reply.json()["recovery_codes"]


async def actions(client: Client) -> list[str]:
    async with client.services.sessions() as session:
        return list(await session.scalars(select(AuditRow.action).order_by(AuditRow.seq)))


# --- codes ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "expected"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")],
)
def test_codes_are_those_of_rfc_6238(at: int, expected: str) -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # pragma: allowlist secret - from the RFC
    assert two_step.code_at(secret, at // 30) == expected
    assert two_step.step_of(secret, expected, at) == at // 30
    assert two_step.step_of(secret, expected, at + 30) == at // 30  # a slow phone
    assert two_step.step_of(secret, expected, at + 90) is None


def test_a_secret_is_encrypted_for_one_user() -> None:
    seal = two_step.Seal(SecretStr("k" * 32))
    kept = seal.close("ABCDEFGH", "asha")
    assert "ABCDEFGH" not in kept and seal.open(kept, "asha") == "ABCDEFGH"
    for other, user in ((seal, "ravi"), (two_step.Seal(SecretStr("x" * 32)), "asha")):
        with pytest.raises(ApiError):
            other.open(kept, user)
    with pytest.raises(ApiError):
        two_step.Seal(None).open(kept, "asha")
    # What was kept before there was a key can still be read.
    assert seal.open(two_step.Seal(None).close("ABCDEFGH", "asha"), "asha") == "ABCDEFGH"


# --- two-step sign-in -----------------------------------------------------------------------------


async def test_the_second_step(connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    async with connect(harness_password=PASSWORD, two_step_secret="s" * 32) as client:
        await start(client)
        asha = await person(client, "asha")
        secret, spare = await turn_on(asha, clock)
        assert len(set(spare)) == 10
        account = (await asha.get(MINE)).json()
        assert (account["two_step"], account["recovery_codes_left"]) == (True, 10)

        phone = client_for(client)
        reply = await sign_in(phone, "asha")
        assert (reply.status_code, reply.json()) == (202, {"next": "code"})
        cookie = reply.headers["set-cookie"].lower()
        assert cookie.startswith("harness_login_step=") and "httponly" in cookie
        assert "samesite=strict" in cookie and "path=/api/v1/session" in cookie
        # The password alone opens nothing.
        assert (await phone.get(DATA)).status_code == 401
        now = (await phone.get(SESSION)).json()
        assert (now["authenticated"], now["next"]) == (False, "code")

        assert code(await phone.post(CODE, json={"code": "000000"})) == (401, "wrong_code")
        right = clock.code(secret)
        assert (await phone.post(CODE, json={"code": right})).status_code == 204
        assert (await phone.get(DATA)).status_code == 200
        assert (await phone.get(SESSION)).json()["next"] is None
        # The ticket worked once, and so did the code.
        assert code(await phone.post(CODE, json={"code": right})) == (401, "unauthorized")
        again = client_for(client)
        await sign_in(again, "asha")
        assert code(await again.post(CODE, json={"code": right})) == (401, "wrong_code")

        # A recovery code stands in for the phone, in any case and spacing, and only once.
        typed = spare[3].lower().replace("-", " ")
        assert (await again.post(CODE, json={"code": typed})).status_code == 204
        assert (await again.get(MINE)).json()["recovery_codes_left"] == 9
        await sign_in(again, "asha")
        assert code(await again.post(CODE, json={"code": spare[3]})) == (401, "wrong_code")

        async with client.services.sessions() as session:
            kept = await session.scalar(select(UserRow.totp_secret).where(UserRow.name == "asha"))
            hashes = list(await session.scalars(select(RecoveryCodeRow.code_hash)))
            log = "".join(f"{r.before}{r.after}" for r in await session.scalars(select(AuditRow)))
        assert kept is not None and secret not in kept
        for private in (secret, *spare, *(s.replace("-", "") for s in spare)):
            assert private not in log + "".join(hashes)
        done = await actions(client)
        assert {"account.two_step_on", "session.code_refused", "session.recovery_code"} <= set(done)


async def test_the_second_step_runs_out(connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        asha = await person(client, "asha")
        secret, _ = await turn_on(asha, clock)
        phone = client_for(client)
        assert code(await phone.post(CODE, json={"code": "123456"}, headers=OWN)) == (
            401,
            "unauthorized",
        )
        await sign_in(phone, "asha")
        async with client.services.sessions.begin() as session:
            past = datetime.now(UTC) - timedelta(seconds=1)
            await session.execute(update(LoginStepRow).values(expires_at=past))
        late = await phone.post(CODE, json={"code": clock.code(secret)})
        assert code(late) == (401, "unauthorized") and "password again" in late.text
        # A password that an admin changed meanwhile ends it too.
        await sign_in(phone, "asha")
        await client.patch(f"{USERS}/asha", json={"password": OTHER})
        assert code(await phone.post(CODE, json={"code": clock.code(secret)})) == (
            401,
            "unauthorized",
        )


async def test_guessing_codes_is_limited(connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        asha = await person(client, "asha")
        secret, _ = await turn_on(asha, clock)
        phone = client_for(client, address="10.0.0.9")
        await sign_in(phone, "asha")
        guesses = [(await phone.post(CODE, json={"code": "000000"})).status_code for _ in range(6)]
        assert guesses == [401] * 5 + [429]
        assert (await phone.post(CODE, json={"code": clock.code(secret)})).status_code == 429
        assert (await actions(client)).count("session.locked") == 1


async def test_turning_it_on_ends_the_other_sessions(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        asha = await person(client, "asha")
        other = client_for(client)
        await sign_in(other, "asha")
        wrong = (await asha.post(f"{MINE}/two-step")).json()["secret"]
        # An unproved secret asks nobody for a code.
        assert (await sign_in(client_for(client), "asha")).status_code == 204
        assert code(await asha.post(f"{MINE}/two-step/confirm", json={"code": "000000"})) == (
            401,
            "wrong_code",
        )
        secret, codes = await turn_on(asha, clock)
        assert secret != wrong
        assert (await other.get(DATA)).status_code == 401
        assert (await asha.get(DATA)).status_code == 200
        assert code(await asha.post(f"{MINE}/two-step")) == (409, "conflict")

        fresh = (await asha.post(f"{MINE}/recovery-codes")).json()["recovery_codes"]
        assert not set(fresh) & set(codes)
        assert (await asha.delete(f"{MINE}/two-step")).status_code == 204
        assert (await sign_in(other, "asha")).status_code == 204
        async with client.services.sessions() as session:
            assert (await session.scalars(select(RecoveryCodeRow))).all() == []


async def test_the_server_can_ask_everyone_for_it(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    async with connect(harness_password=PASSWORD, two_step_required="admins") as client:
        await start(client)
        assert (await client.get(DATA)).status_code == 200  # the owner has no app to set up
        ravi = await person(client, "ravi", "trader")
        assert (await ravi.get(DATA)).status_code == 200
        asha = await person(client, "asha", "admin")
        assert code(await asha.get(DATA)) == (403, "step_required")
        now = (await asha.get(SESSION)).json()
        assert (now["authenticated"], now["role"], now["next"]) == (True, None, "set_up_two_step")
        await turn_on(asha, clock)
        assert (await asha.get(DATA)).status_code == 200
        assert (await asha.get(SESSION)).json()["role"] == "admin"


# --- passwords ------------------------------------------------------------------------------------


async def test_a_temporary_password_opens_only_the_change(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        made = await client.post(
            USERS, json={"name": "asha", "role": "admin", "password": PASSWORD}
        )
        assert made.json()["must_change_password"] is True  # unless the caller says otherwise
        asha = client_for(client)
        assert (await sign_in(asha, "asha")).status_code == 204
        for method, path in (
            ("GET", DATA),
            ("GET", USERS),
            ("GET", "/api/v1/market/stream"),
            ("POST", "/api/v1/paper/orders"),
            ("DELETE", f"{USERS}/asha"),
        ):
            assert code(await asha.request(method, path)) == (403, "step_required"), path
        now = (await asha.get(SESSION)).json()
        assert (now["role"], now["next"]) == (None, "change_password")

        change = f"{MINE}/password"
        wrong = await asha.post(change, json={"current": OTHER, "new": OTHER})
        assert code(wrong) == (401, "wrong_password")
        same = await asha.post(change, json={"current": PASSWORD, "new": PASSWORD})
        assert code(same) == (422, "invalid_request")
        for weak in ("short", "password1234", "asha12345678", "aaaaaaaaaaaaaaaa"):
            refused = await asha.post(change, json={"current": PASSWORD, "new": weak})
            assert refused.status_code == 422, weak
            assert weak not in refused.text
        assert (await asha.post(change, json={"current": PASSWORD, "new": OTHER})).is_success
        assert (await asha.get(USERS)).status_code == 200
        assert (await sign_in(client_for(client), "asha")).status_code == 401
        assert (await sign_in(client_for(client), "asha", OTHER)).status_code == 204


async def test_a_temporary_password_runs_out(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        await add(client, "asha", temporary=True)
        async with client.services.sessions.begin() as session:
            old = datetime.now(UTC) - timedelta(days=8)
            await session.execute(update(UserRow).values(password_set_at=old))
        late = client_for(client)
        assert code(await sign_in(late, "asha")) == (403, "account_off")
        assert code(await sign_in(late, "asha", OTHER)) == (401, "wrong_password")
        assert (await client.patch(f"{USERS}/asha", json={"password": OTHER})).is_success
        assert (await sign_in(late, "asha", OTHER)).status_code == 204


async def test_a_new_password_ends_every_session_and_opens_a_new_one(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        asha = await person(client, "asha")
        other = client_for(client)
        await sign_in(other, "asha")
        before = asha.cookies["harness_session"]
        body = {"current": PASSWORD, "new": OTHER}
        assert (await asha.post(f"{MINE}/password", json=body)).status_code == 204
        assert asha.cookies["harness_session"] != before
        assert (await asha.get(DATA)).status_code == 200
        assert (await other.get(DATA)).status_code == 401
        stolen = {"Cookie": f"harness_session={before}"}
        assert (await client_for(client).get(DATA, headers=stolen)).status_code == 401
        # Guessing the current one is limited like a sign-in.
        guess = {"current": "x", "new": PASSWORD}
        tries = [(await asha.post(f"{MINE}/password", json=guess)).status_code for _ in range(6)]
        assert tries == [401] * 5 + [429]


@pytest.mark.parametrize(
    ("password", "easy"),
    [
        ("password2026!", True),
        ("123456789012", True),
        ("qwertyuiopas", True),
        ("abababababab", True),
        ("asha.2026.2026", True),
        ("correct horse battery", False),
        ("mangoes over asha", False),
        ("8f3Kq-29vLmz-77", False),
    ],
)
def test_easy_passwords_are_refused(password: str, easy: bool) -> None:
    assert (weakness(password, "asha") is not None) is easy


# --- limits ---------------------------------------------------------------------------------------


async def test_a_name_is_locked_for_tries_from_everywhere(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, login_attempts_per_name=3) as client:
        await start(client)
        await add(client, "asha")
        answers = {}
        for name in ("asha", "nobody"):
            answers[name] = [
                (await sign_in(client_for(client, address=f"10.0.{i}.1"), name, OTHER))
                for i in range(4)
            ]
            assert [r.status_code for r in answers[name]] == [401, 401, 401, 429]
        # The lock looks the same for a name that doesn't exist.
        assert [r.json() for r in answers["asha"]] == [r.json() for r in answers["nobody"]]
        assert "Wait 15 minutes" in answers["asha"][3].text
        assert 890 < int(answers["asha"][3].headers["retry-after"]) <= 900
        assert (await actions(client)).count("session.locked") == 2
        # An admin's new password opens it again.
        assert (await sign_in(client_for(client), "asha")).status_code == 429
        await client.patch(f"{USERS}/asha", json={"password": OTHER})
        assert (await sign_in(client_for(client), "asha", OTHER)).status_code == 204


async def test_a_screen_that_nobody_uses_does_not_keep_the_session(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await sign_in(client, None)

        async def seen() -> datetime:
            async with client.services.sessions() as session:
                return (await session.scalars(select(LoginSessionRow.last_seen_at))).one()

        async with client.services.sessions.begin() as session:
            old = datetime.now(UTC) - timedelta(minutes=30)
            await session.execute(update(LoginSessionRow).values(last_seen_at=old))
        idle = {"X-User-Idle": "1"}
        assert (await client.get(DATA, headers=idle)).status_code == 200
        view = (await client.get(SESSION, headers=idle)).json()
        assert await seen() == old
        assert 29 * 60 < view["idle_seconds_left"] <= 30 * 60
        view = (await client.get(SESSION)).json()
        assert await seen() > old
        assert 59 * 60 < view["idle_seconds_left"] <= 60 * 60
        assert 11 * 3600 < view["seconds_left"] <= 12 * 3600


# --- your own sessions ----------------------------------------------------------------------------


async def test_you_see_and_end_only_your_own_sessions(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        asha, ravi = await person(client, "asha"), await person(client, "ravi")
        laptop = client_for(client, address="10.0.0.7")
        laptop.headers["user-agent"] = "Mozilla/5.0 (X11; Linux) Firefox/150.0"
        await sign_in(laptop, "asha")

        async def listed(who: Client) -> list[dict[str, Any]]:
            return list((await who.get(f"{MINE}/sessions")).json()["sessions"])

        mine = await listed(asha)
        assert [s["current"] for s in mine] == [False, True]
        assert (mine[0]["client"], "Firefox" in mine[0]["agent"]) == ("10.0.0.7", True)
        assert len(await listed(ravi)) == len(await listed(client)) == 1
        users = {u["name"]: u for u in (await client.get(USERS)).json()["users"]}
        assert (users["asha"]["sessions"], users["ravi"]["sessions"]) == (2, 1)
        assert users["asha"]["last_login_at"] is not None

        for path in (mine[0]["id"], mine[0]["id"][:8], "%", "x" * 16):
            assert code(await ravi.delete(f"{MINE}/sessions/{path}")) == (404, "not_found")
        assert (await laptop.get(DATA)).status_code == 200
        assert (await asha.delete(f"{MINE}/sessions/{mine[0]['id']}")).status_code == 204
        assert (await laptop.get(DATA)).status_code == 401

        await sign_in(laptop, "asha")
        assert (await asha.delete(f"{MINE}/sessions")).json() == {"ended": 1}
        assert (await laptop.get(DATA)).status_code == 401
        for who in (asha, ravi, client):
            assert (await who.get(DATA)).status_code == 200


async def test_the_owner_and_scripts_have_no_account_to_change(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, harness_api_token="script-token") as client:
        token = {"Authorization": "Bearer script-token"}
        assert code(await client.get(MINE, headers=token)) == (403, "forbidden")
        await sign_in(client, None)
        assert (await client.get(MINE)).json()["kind"] == "owner"
        body = {"current": PASSWORD, "new": OTHER}
        assert code(await client.post(f"{MINE}/password", json=body)) == (409, "conflict")
        assert code(await client.post(f"{MINE}/two-step")) == (409, "conflict")
    async with connect() as client:
        assert (await client.get(MINE)).json()["kind"] == "local"
        assert (await client.get(f"{MINE}/sessions")).json() == {"sessions": []}
        assert code(await client.delete(f"{MINE}/sessions")) == (409, "conflict")


# --- what an admin does ---------------------------------------------------------------------------


async def test_turning_an_account_off_and_on(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await sign_in(client, None)
        asha = await person(client, "asha", "admin")
        ravi = await person(client, "ravi")
        off = await asha.patch(f"{USERS}/ravi", json={"disabled": True})
        assert (off.json()["disabled"], off.json()["sessions"]) == (True, 0)
        assert (await ravi.get(DATA)).status_code == 401
        assert code(await sign_in(ravi, "ravi")) == (403, "account_off")
        # Only someone with the right password learns that.
        assert code(await sign_in(ravi, "ravi", OTHER)) == (401, "wrong_password")
        assert (await asha.patch(f"{USERS}/ravi", json={"disabled": False})).is_success
        assert (await sign_in(ravi, "ravi")).status_code == 204

        # An admin who is turned off doesn't count as one.
        assert code(await asha.patch(f"{USERS}/asha", json={"disabled": True})) == (409, "conflict")
        await add(client, "devi", "admin")
        assert (await asha.patch(f"{USERS}/devi", json={"disabled": True})).is_success
        assert code(await asha.patch(f"{USERS}/asha", json={"role": "viewer"})) == (409, "conflict")
        assert code(await asha.delete(f"{USERS}/asha")) == (409, "conflict")


async def test_an_admin_signs_someone_out_and_resets_their_phone(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        asha = await person(client, "asha")
        assert (await client.delete(f"{USERS}/asha/sessions")).status_code == 204
        assert (await asha.get(DATA)).status_code == 401
        await sign_in(asha, "asha")
        await turn_on(asha, clock)
        reset = await client.delete(f"{USERS}/asha/two-step")
        assert reset.json()["two_step"] is False
        assert (await asha.get(DATA)).status_code == 401
        assert (await sign_in(asha, "asha")).status_code == 204
        assert code(await client.delete(f"{USERS}/nobody/two-step")) == (404, "not_found")
        async with client.services.sessions() as session:
            found = await session.execute(
                select(AuditRow.action, AuditRow.target).where(AuditRow.action.startswith("user."))
            )
        assert [tuple(row) for row in found.all()] == [
            ("user.add", "root"),
            ("user.add", "asha"),
            ("user.sign_out", "asha"),
            ("user.two_step_reset", "asha"),
        ]


async def test_the_permission_list(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        viewer = await person(client, "vani", "viewer")
        found = (await viewer.get("/api/v1/permissions")).json()["permissions"]
        by_key = {one["key"]: one for one in found}
        assert by_key["order.place"]["roles"] == ["trader", "admin"]
        assert by_key["users.manage"]["roles"] == ["admin"]
        assert by_key["users.manage"]["recent_login"] is True


async def test_the_reset_command_lets_a_locked_out_admin_back_in(
    connect: Connect, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    async with connect() as client:
        client.headers.update(OWN)
        root = await person(client, "root", "admin")
        await turn_on(root, clock)
        settings = Settings(database_url=database_url)
        await command.reset(settings, "ROOT ", OTHER)
        assert (await root.get(DATA)).status_code == 401
        assert (await sign_in(root, "root", OTHER)).status_code == 204
        assert (await root.get(SESSION)).json()["next"] == "change_password"
        assert {"user.two_step_reset", "user.change"} <= set(await actions(client))
        with pytest.raises(ApiError):
            await command.reset(settings, "nobody", OTHER)


# --- going back a version -------------------------------------------------------------------------


async def test_a_step_back_leaves_nobody_in_without_their_second_step(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await start(client)
        await person(client, "asha", temporary=True)
        await person(client, "ravi")
        await downgrade(client.services.engine, "0015")
        async with client.services.sessions() as session:
            open_now = await session.scalar(text("SELECT count(*) FROM login_sessions"))
        assert open_now == 2  # the owner and ravi
        await migrate(client.services.engine)
