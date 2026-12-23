"""What is connected, as a tool, so that the agent can say why something is missing."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from harness.tools import Health, Tool, ToolInput, ToolRegistry, ToolResult


class ServiceStatusInput(ToolInput):
    """Takes no arguments."""


class ServiceStatusConnector:
    name = "app"
    title = "This app"

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_service_status",
                description="Which services are connected, whether each is healthy, and why not. "
                "Use it when the person asks what works here, or when a tool can't answer.",
                input_model=ServiceStatusInput,
                handler=self._status,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        return Health.OK, "Running. Live trading is off."

    async def _status(self, _: ServiceStatusInput) -> ToolResult:
        found = await self._registry.statuses()
        working = sum(s.health is Health.OK for s in found)
        return ToolResult(
            summary=f"{working} of {len(found)} services are working normally.",
            data={"services": [s.model_dump(mode="json", exclude={"tools"}) for s in found]},
            source=self.title,
            as_of=datetime.now(UTC).isoformat(),
        )
