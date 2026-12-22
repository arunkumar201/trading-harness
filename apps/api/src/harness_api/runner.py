"""Runs tools for the REST API and the chat, with a time limit and safe error messages."""

from __future__ import annotations

import asyncio
from typing import Any

import structlog
from harness.tools import Tool, ToolError, ToolRegistry, ToolResult

from harness_api.db import is_database_down
from harness_api.http import DATABASE_DOWN, ApiError

log = structlog.get_logger("harness_api.tools")


class ToolRunner:
    def __init__(self, registry: ToolRegistry, timeout: float) -> None:
        self.registry = registry
        self._timeout = timeout

    def tools(self) -> list[Tool]:
        return self.registry.tools()

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Every failure comes out as a ToolError whose text is safe to show."""
        try:
            async with asyncio.timeout(self._timeout):
                return await self.registry.run(name, arguments)
        except ToolError:
            raise
        except TimeoutError:
            log.warning("tool_timeout", tool=name)
            raise ToolError(f"{name} took longer than {self._timeout:g} seconds.") from None
        except ApiError as error:  # such as a rate limit
            raise ToolError(error.message) from error
        except Exception as error:
            if is_database_down(error):
                raise ToolError(DATABASE_DOWN) from error
            log.exception("tool_failed", tool=name)
            raise ToolError(f"{name} failed because of a problem on our side.") from None
