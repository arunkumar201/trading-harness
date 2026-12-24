"""Puts the plan's limit in front of the alert tools, which come from another package."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from harness.tools import Connector, Health, Tool, ToolResult

from harness_api.billing.service import Billing
from harness_api.tenancy import current_organisation


class MeteredAlerts:
    """The alert tools, with a check before one more alert becomes active."""

    def __init__(self, alerts: Connector, billing: Billing) -> None:
        self._alerts = alerts
        self._billing = billing
        self.name = alerts.name
        self.title = alerts.title
        # One at a time in each organisation, or two could both take its last place. Only one process
        # has the alerts.
        self._one: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def tools(self) -> Iterable[Tool]:
        return [self._metered(tool) for tool in self._alerts.tools()]

    async def status(self) -> tuple[Health, str]:
        return await self._alerts.status()

    def _metered(self, tool: Tool) -> Tool:
        if tool.name not in ("create_alert", "set_alert_enabled"):
            return tool

        async def run(arguments: Any) -> ToolResult:
            async with self._one[current_organisation()]:
                if getattr(arguments, "enabled", True):  # pausing one needs no room
                    await self._billing.check_alerts()
                return await tool.handler(arguments)

        return replace(tool, handler=run)
