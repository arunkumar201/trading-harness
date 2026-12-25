"""What can go wrong with a broker. Every message is safe to show to the person."""

from __future__ import annotations

from harness.tools import ToolError


class BrokerError(ToolError):
    """The broker refused, or didn't answer."""


class LoginEnded(BrokerError):
    """The keys or today's login no longer work."""


class Rejected(BrokerError):
    """The broker looked at the request and said no. Nothing was changed."""


class OutcomeUnknown(BrokerError):
    """A change was sent and no answer came. Look it up before anything; never send it again."""
