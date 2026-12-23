"""Makes an admin: ``python -m harness_api.auth create-admin``. It asks for name and password."""

from __future__ import annotations

import argparse
import asyncio
import getpass

from pydantic import ValidationError

from harness_api.audit import Audit
from harness_api.auth.users import Users
from harness_api.context import Role
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.http import ApiError
from harness_api.schemas import NewUserRequest
from harness_api.settings import Settings


async def create_admin(settings: Settings, name: str, password: str) -> str:
    asked = NewUserRequest.model_validate({"name": name, "password": password, "role": "admin"})
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        if settings.auto_migrate:
            await migrate(engine)
        users = Users(create_sessions(engine), Audit(settings.code_version))
        return (await users.add(asked.name, Role.ADMIN, asked.password.get_secret_value())).name
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m harness_api.auth")
    parser.add_argument("command", choices=["create-admin"])
    parser.parse_args()
    name = input("Name: ")
    # Typed and not an argument, so it is in no shell history and no process list.
    password = getpass.getpass("Password, 12 characters or more: ")
    if getpass.getpass("The same password again: ") != password:
        print("The two passwords differ. Nothing was changed.")
        return 1
    try:
        made = asyncio.run(create_admin(Settings(), name, password))
    except ValidationError as error:
        # Only the reasons: the error itself would repeat what was typed.
        print("; ".join(str(e["msg"]) for e in error.errors(include_input=False)))
        return 1
    except ApiError as error:
        print(error.message)
        return 1
    print(f"{made} can sign in as an admin now.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
