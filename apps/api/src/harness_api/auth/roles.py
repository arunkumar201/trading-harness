"""What a route asks of its caller. Every route names a role, and a test fails on one without."""

from __future__ import annotations

from dataclasses import dataclass

from starlette.requests import HTTPConnection

from harness_api.context import Caller, Role
from harness_api.http import ApiError


def caller_of(connection: HTTPConnection) -> Caller:
    """The caller that the middleware found. This refuses a request that somehow missed it."""
    who = connection.scope.get("state", {}).get("caller")
    if not isinstance(who, Caller):
        raise ApiError(401, "unauthorized", "Log in or send a valid token.")
    return who


def check_role(who: Caller, needed: Role) -> None:
    if who.role is None or not who.role.covers(needed):
        raise ApiError(403, "forbidden", f"Your login can't do this. It needs {needed} rights.")


def check_fresh_login(who: Caller) -> None:
    if not who.is_person:
        raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")
    if not who.fresh:
        raise ApiError(
            403, "fresh_login_required", "Log in again first. This needs a recent login."
        )


@dataclass(frozen=True, slots=True)
class RoleCheck:
    needed: Role

    def __call__(self, connection: HTTPConnection) -> None:
        check_role(caller_of(connection), self.needed)


def require_role(needed: Role) -> RoleCheck:
    """``Depends(require_role(Role.TRADER))`` on a route or a WebSocket."""
    return RoleCheck(needed)


def require_fresh_login(connection: HTTPConnection) -> None:
    """A person who signed in a few minutes ago (``FRESH_LOGIN_MINUTES``), at the screen now."""
    check_fresh_login(caller_of(connection))
