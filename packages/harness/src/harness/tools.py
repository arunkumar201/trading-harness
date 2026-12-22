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

There is deliberately no effect for a real order.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Effect(StrEnum):
    READ = "read"
    SIMULATE = "simulate"
    ACT = "act"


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
    demo data.
    """

    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    source: str
    as_of: str | None = None
    synthetic: bool = False


class ConnectorStatus(BaseModel):
    name: str
    title: str
    health: Health
    detail: str
    tools: list[str] = Field(default_factory=list)


class ToolError(Exception):
    """An expected failure with a message that is safe to show to the user."""


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    input_model: type[ToolInput]
    handler: Callable[[Any], Awaitable[ToolResult]]
    effect: Effect = Effect.READ


@runtime_checkable
class Connector(Protocol):
    name: str
    title: str

    def tools(self) -> Iterable[Tool]: ...

    async def status(self) -> tuple[Health, str]: ...


class ToolRegistry:
    """Holds every connector and runs tools by name."""

    def __init__(self, connectors: Iterable[Connector] = ()) -> None:
        self._connectors: dict[str, Connector] = {}
        self._tools: dict[str, Tool] = {}
        for connector in connectors:
            self.register(connector)

    def register(self, connector: Connector) -> None:
        if connector.name in self._connectors:
            raise ValueError(f"connector {connector.name!r} is already registered")
        tools = list(connector.tools())
        names = [tool.name for tool in tools]
        clash = {n for n in names if n in self._tools or names.count(n) > 1}
        if clash:
            raise ValueError(f"tool names already in use: {sorted(clash)}")
        self._connectors[connector.name] = connector
        self._tools.update({tool.name: tool for tool in tools})

    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolError(f"There is no tool named {name}.") from None

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self.get(name)
        try:
            parsed = tool.input_model.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors()
            )
            raise ToolError(f"{name} got arguments it can't use: {problems}") from exc
        return await tool.handler(parsed)

    async def statuses(self) -> list[ConnectorStatus]:
        out: list[ConnectorStatus] = []
        for connector in self._connectors.values():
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
                    tools=[tool.name for tool in connector.tools()],
                )
            )
        return out
