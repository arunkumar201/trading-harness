"""The one interface every service uses to join the app and the chat.

A service implements :class:`Connector`. It says whether it is healthy and lists its tools.
The API builds one :class:`ToolRegistry` from all connectors, and the chat agent, the REST API
and the dashboard only ever talk to the registry. Adding a service means adding a connector;
the agent does not change.

Every tool declares its ``effect``:

* ``read`` looks something up or computes something.
* ``simulate`` changes paper-trading state only.
* ``act`` starts or stops work that costs money or time, such as research. It never touches the
  paper account, and chat allows it only when the person's own message asks.
* ``admin`` changes a limit, a setting or the app itself. The registry never lists or runs one,
  because everything that asks the registry may be an agent. A person does it on its own route.

There is deliberately no effect for a real order.

``ToolRegistry.run`` checks the arguments and stops a tool at its time limit, so no tool has to.
Test each new tool with :func:`harness.tools.testing.assert_tool_contract`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 30.0


class Effect(StrEnum):
    READ = "read"
    SIMULATE = "simulate"
    ACT = "act"
    ADMIN = "admin"


class Health(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    DOWN = "down"
    NOT_CONFIGURED = "not_configured"


class ToolInput(BaseModel):
    """Base class for tool arguments. Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")


class ToolResult(BaseModel):
    """What a tool returns.

    ``summary`` is one or two plain sentences. ``data`` is JSON-safe detail for the UI.
    ``source`` and ``as_of`` say where the figures came from and when; ``synthetic`` marks
    demo data. ``untrusted_text`` repeats the strings in ``data`` that strangers wrote, such as
    headlines, so that the chat can mark them for the model. They never belong in ``summary``.
    """

    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    source: str
    as_of: str | None = None
    synthetic: bool = False
    # Only for the code that talks to a model, so it is left out of every answer and saved chat.
    untrusted_text: list[str] = Field(default_factory=list, exclude=True)


class ConnectorStatus(BaseModel):
    name: str
    title: str
    health: Health
    detail: str
    tools: list[str] = Field(default_factory=list)


class ToolError(Exception):
    """An expected failure with a message that is safe to show to the user."""


class ToolInputError(ToolError):
    """The arguments don't fit the tool's input model. The tool did not run."""


class ToolTimeout(ToolError):
    """The tool was stopped at its time limit."""


class ToolUnavailable(ToolError):
    """The tool, or a service it needs, can't answer now."""


class ToolForbidden(ToolError):
    """An agent asked for an ``admin`` tool."""


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    input_model: type[ToolInput]
    handler: Callable[[Any], Awaitable[ToolResult]]
    effect: Effect = Effect.READ
    timeout_s: float | None = None  # None means the registry's limit


@runtime_checkable
class Connector(Protocol):
    name: str
    title: str

    def tools(self) -> Iterable[Tool]: ...

    async def status(self) -> tuple[Health, str]: ...


class ToolRegistry:
    """Holds every connector and runs tools by name. ``admin`` tools are refused to every caller."""

    def __init__(
        self, connectors: Iterable[Connector] = (), *, timeout_s: float = DEFAULT_TIMEOUT_S
    ) -> None:
        self._timeout_s = timeout_s
        self._connectors: dict[str, Connector] = {}
        self._tools: dict[str, Tool] = {}
        self._names: dict[str, list[str]] = {}
        """Of each connector's tools. Some connectors build their tools again when asked."""
        self._off: set[str] = set()  # connectors
        for connector in connectors:
            self.register(connector)

    def register(self, connector: Connector) -> None:
        if connector.name in self._connectors:
            raise ValueError(f"connector {connector.name!r} is already registered")
        self._add(connector)

    def put(self, connector: Connector) -> None:
        """Register it and switch it on. It takes the place of one with the same name."""
        old = self._connectors.pop(connector.name, None)
        mine = set(self._names[old.name]) if old else set()
        before = self._tools
        self._tools = {name: tool for name, tool in before.items() if name not in mine}
        try:
            self._add(connector)
        except ValueError:
            self._tools = before
            if old:
                self._connectors[old.name] = old
            raise
        self._off.discard(connector.name)

    def switch_off(self, name: str) -> None:
        """Offer its tools to nobody until ``put``. It stays in ``statuses``, but isn't asked."""
        if name in self._connectors:
            self._off.add(name)

    def _add(self, connector: Connector) -> None:
        tools = list(connector.tools())
        names = [tool.name for tool in tools]
        clash = {n for n in names if n in self._tools or names.count(n) > 1}
        if clash:
            raise ValueError(f"tool names already in use: {sorted(clash)}")
        self._connectors[connector.name] = connector
        self._names[connector.name] = names
        self._tools.update({tool.name: tool for tool in tools})

    def tools(self) -> list[Tool]:
        """The ones that work now, for whoever offers them to an agent. Ask again each time."""
        hidden = {tool for name in self._off for tool in self._names[name]}
        return [
            tool
            for tool in self._tools.values()
            if tool.effect is not Effect.ADMIN and tool.name not in hidden
        ]

    def owners(self) -> dict[str, str]:
        """The name of the connector behind each tool."""
        return {tool: connector for connector, tools in self._names.items() for tool in tools}

    def knows(self, name: str) -> bool:
        """Also of a tool that is switched off."""
        return name in self._tools and self._tools[name].effect is not Effect.ADMIN

    def get(self, name: str) -> Tool:
        try:
            tool = self._tools[name]
        except KeyError:
            raise ToolError(f"There is no tool named {name}.") from None
        if tool.effect is Effect.ADMIN:
            log.warning("tool_forbidden", extra={"tool": name})
            raise ToolForbidden(f"{name} is not for agents. Only a person can do this.")
        for off in self._off:
            if name in self._names[off]:
                raise ToolUnavailable(switched_off(self._connectors[off].title))
        return tool

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        return await _call(self.get(name), arguments, self._timeout_s)

    async def statuses(self) -> list[ConnectorStatus]:
        out: list[ConnectorStatus] = []
        for connector in list(self._connectors.values()):
            is_off = connector.name in self._off
            if is_off:
                health, detail = Health.NOT_CONFIGURED, switched_off(connector.title)
            else:
                try:
                    health, detail = await connector.status()
                except Exception as exc:  # one broken service must not hide the others
                    health, detail = Health.DOWN, f"Health check failed ({type(exc).__name__})."
            out.append(
                ConnectorStatus(
                    name=connector.name,
                    title=connector.title,
                    health=health,
                    detail=detail,
                    tools=list(self._names[connector.name]),
                )
            )
        return out


def switched_off(title: str) -> str:
    return f"{title} isn't connected. Whoever runs this server can turn it on."


async def _call(tool: Tool, arguments: dict[str, Any], default_timeout_s: float) -> ToolResult:
    try:
        parsed = tool.input_model.model_validate(arguments)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors()
        )
        raise ToolInputError(f"{tool.name} got arguments it can't use: {problems}") from exc
    seconds = default_timeout_s if tool.timeout_s is None else tool.timeout_s
    # shortcut: this stops the wait, not a thread the tool started; a tool that computes for long
    # needs a process it can kill, as the API's backtest pool does.
    try:
        async with asyncio.timeout(seconds) as limit:
            return await tool.handler(parsed)
    except TimeoutError:
        if not limit.expired():  # the tool's own, such as a slow socket
            raise
        raise ToolTimeout(f"{tool.name} took longer than {seconds:g} seconds.") from None
