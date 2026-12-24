"""For whoever runs the server. The first two ask for a name and a password.

    python -m harness_api.auth create-admin
    python -m harness_api.auth reset
    python -m harness_api.auth make-operator
    python -m harness_api.auth end-operator

``reset`` is for someone who can't get in and has no admin to ask. It turns the account on, takes
its two-step sign-in off and sets a temporary password.

An operator manages the organisations on this server, and must use an authenticator app. It gives
no access to what is in them. These two ask for the name alone, of someone in the first one.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pydantic import ValidationError

from harness_api.audit import Audit
from harness_api.auth import Logins
from harness_api.auth.users import Users
from harness_api.context import Role
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.http import ApiError
from harness_api.schemas import NewUserRequest
from harness_api.settings import Settings


@asynccontextmanager
async def _users(settings: Settings) -> AsyncIterator[Users]:
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        if settings.auto_migrate:
            await migrate(engine)
        sessions, audit = create_sessions(engine), Audit(settings.code_version)
        yield Logins(sessions, audit, settings).users
    finally:
        await engine.dispose()


async def create_admin(settings: Settings, name: str, password: str) -> str:
    asked = NewUserRequest.model_validate({"name": name, "password": password, "role": "admin"})
    async with _users(settings) as users:
        return (await users.add(asked.name, Role.ADMIN, asked.password.get_secret_value())).name


async def reset(settings: Settings, name: str, password: str) -> str:
    asked = NewUserRequest.model_validate({"name": name, "password": password, "role": "viewer"})
    async with _users(settings) as users:
        given = asked.password.get_secret_value()
        await users.change(asked.name, password=given, temporary=True, disabled=False)
        return (await users.reset_two_step(asked.name)).name


_OPERATOR = {"make-operator": True, "end-operator": False}


async def set_operator(settings: Settings, name: str, operator: bool) -> str:
    async with _users(settings) as users:
        done = (await users.set_operator(name.strip().lower(), operator)).name
    return f"{done} is an operator now." if operator else f"{done} is no operator any more."


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m harness_api.auth")
    parser.add_argument("command", choices=["create-admin", "reset", *_OPERATOR])
    command = parser.parse_args().command
    making = command == "create-admin"
    name = input("Name: ")
    if command in _OPERATOR:
        try:
            print(asyncio.run(set_operator(Settings(), name, _OPERATOR[command])))
        except ApiError as error:
            print(error.message)
            return 1
        return 0
    # Typed and not an argument, so it is in no shell history and no process list.
    password = getpass.getpass("Password, 12 characters or more: ")
    if getpass.getpass("The same password again: ") != password:
        print("The two passwords differ. Nothing was changed.")
        return 1
    try:
        done = asyncio.run((create_admin if making else reset)(Settings(), name, password))
    except ValidationError as error:
        # Only the reasons: the error itself would repeat what was typed.
        print("; ".join(str(e["msg"]) for e in error.errors(include_input=False)))
        return 1
    except ApiError as error:
        print(error.message)
        return 1
    if making:
        print(f"{done} can sign in as an admin now.")
    else:
        print(f"{done} can sign in with this password now, and must choose another one then.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
