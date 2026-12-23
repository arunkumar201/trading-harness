"""Runs tools for the REST API and the chat, with safe error messages."""

from __future__ import annotations

from typing import Any

import structlog
from harness.tools import (
    Tool,
    ToolError,
    ToolRegistry,
    ToolResult,
    ToolTimeout,
    ToolUnavailable,
)

from harness_api.db import is_database_down
from harness_api.http import DATABASE_DOWN, ApiError

log = structlog.get_logger("harness_api.tools")


class ToolRunner:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def tools(self) -> list[Tool]:
        return self.registry.tools()

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Every failure comes out as a ToolError whose text is safe to show."""
        try:
            return await self.registry.run(name, arguments)
        except ToolTimeout:
            log.warning("tool_timeout", tool=name)
            raise
        except ToolError:
            raise
        except ApiError as error:  # such as a rate limit
            raise ToolError(error.message) from error
        except Exception as error:
            if is_database_down(error):
                raise ToolUnavailable(DATABASE_DOWN) from error
            log.exception("tool_failed", tool=name)
            raise ToolUnavailable(f"{name} failed because of a problem on our side.") from None
