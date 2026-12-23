"""Who is asking, and under which trace id. Set once per request and read by logs and audit."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Literal

from harness.risk.state import Actor, ActorKind

# session: a person who logged in. token: a script. local: this machine, with no login set up.
# anonymous: only the login endpoints. system: the app itself.
Kind = Literal["session", "token", "local", "anonymous", "system"]


@dataclass(frozen=True, slots=True)
class Caller:
    kind: Kind = "system"
    client: str = ""
    session: str = ""  # the start of the session's hash, never the cookie
    fresh: bool = False  # logged in a short time ago
    trace_id: str = ""
    conversation: str = ""  # set while the chat, and not a button, is acting

    @property
    def actor(self) -> str:
        """The name that goes in the audit log."""
        name = f"{self.kind}:{self.session}" if self.session else self.kind
        return f"{name}/chat" if self.conversation else name

    @property
    def is_person(self) -> bool:
        """Someone at the screen: not a script, not the chat and not the app itself."""
        return self.kind in ("session", "local") and not self.conversation

    @property
    def as_actor(self) -> Actor:
        """The same caller for the core. There is one login, and it owns the account."""
        if self.is_person:
            return Actor(ActorKind.PERSON, self.actor, admin=True, fresh_login=self.fresh)
        return Actor(ActorKind.AGENT if self.conversation else ActorKind.SYSTEM, self.actor)

    @property
    def rate_key(self) -> str:
        return f"{self.kind}:{self.client}"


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
