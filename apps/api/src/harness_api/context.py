"""Who is asking, and under which trace id. Set once per request and read by logs and audit."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from harness.risk.state import Actor, ActorKind

# session: a person who logged in. token: a script. local: this machine, with no login set up.
# mcp: a person's own AI assistant, with a key they made; it only reads.
# goal: what a person asked for in advance, with nobody at the screen; it only reads.
# anonymous: only the login endpoints. system: the app itself.
Kind = Literal["session", "token", "local", "mcp", "goal", "anonymous", "system"]
# What a person still has to do before their login may do anything else.
Step = Literal["code", "change_password", "set_up_two_step"]

OWNER = "owner"
"""Whoever runs this app: the login with the password from the settings, or this machine."""

IDEA_DESK = "idea-desk"
"""Whose research the evening's brief needs (``worker.jobs.idea_desk``). No person has this id."""

FIRST_ORGANISATION = "default"
"""The id of the organisation that every installation starts with. Most never have another."""

PLATFORM = "platform"
"""Whose audit rows are about the installation itself, such as a new organisation. It is no
organisation: nobody belongs to it, and only an operator reads them."""


class Role(StrEnum):
    """What a caller may do. Each role may also do what the ones before it may."""

    VIEWER = "viewer"
    """Read, with the tools that only read too."""
    TRADER = "trader"
    """Trade on paper, stop trading, use the chat and run backtests."""
    ADMIN = "admin"
    """Change limits, start trading again and manage users."""

    def covers(self, needed: Role) -> bool:
        order = list(Role)
        return order.index(self) >= order.index(needed)


@dataclass(frozen=True, slots=True)
class Caller:
    kind: Kind = "system"
    client: str = ""
    role: Role | None = None  # none: may use no route that asks for a role
    user: str = ""  # the name of a person with a login of their own
    session: str = ""  # the start of the session's hash, never the cookie
    fresh: bool = False  # logged in a short time ago
    trace_id: str = ""
    conversation: str = ""  # set while the chat, and not a button, is acting
    user_id: str = ""  # of the same person. A name can go to someone else later, an id can't
    step: Step | None = None  # with one of these there is no role, so every other route refuses
    # Whose data this caller works with. The app's own work is for the first one, unless it says
    # otherwise; a login always brings its own.
    organisation_id: str = FIRST_ORGANISATION
    operator: bool = False  # runs the platform: organisations, and nothing inside them

    @property
    def actor(self) -> str:
        """The name that goes in the audit log."""
        name = ":".join(part for part in (self.kind, self.user, self.session) if part)
        return f"{name}/chat" if self.conversation else name

    @property
    def owner(self) -> str:
        """Whose chats, backtests, drafts and research these are. Each caller sees only their own.

        Never empty. A caller who is nobody in particular gets a name that no person has.
        """
        if self.user_id:
            return self.user_id
        if self.kind in ("session", "local") and self.role is Role.ADMIN:
            return OWNER
        if self.kind in ("mcp", "goal"):  # only the owner's password has no user row
            return OWNER
        return self.kind

    @property
    def is_person(self) -> bool:
        """Someone at the screen: not a script, not the chat and not the app itself."""
        return self.kind in ("session", "local") and not self.conversation

    @property
    def as_actor(self) -> Actor:
        """The same caller for the core."""
        if self.is_person:
            admin = self.role is Role.ADMIN
            return Actor(ActorKind.PERSON, self.actor, admin=admin, fresh_login=self.fresh)
        return Actor(ActorKind.AGENT if self.conversation else ActorKind.SYSTEM, self.actor)

    @property
    def rate_key(self) -> str:
        """Colleagues behind one address each have their own, and so does each organisation."""
        who = self.user_id or f"{self.kind}:{self.client}"
        return f"{self.organisation_id}:{who}"


_SYSTEM = Caller()
_caller: ContextVar[Caller] = ContextVar("harness_caller", default=_SYSTEM)


def caller() -> Caller:
    return _caller.get()


def set_caller(value: Caller) -> None:
    _caller.set(value)


@contextmanager
def acting_as(value: Caller) -> Iterator[None]:
    """``set_caller`` for the work inside, and then back to the one before."""
    token = _caller.set(value)
    try:
        yield
    finally:
        _caller.reset(token)


def act_for_chat(conversation: str) -> None:
    """From here on, this task acts for the chat and not for a button press."""
    _caller.set(replace(_caller.get(), conversation=conversation))
