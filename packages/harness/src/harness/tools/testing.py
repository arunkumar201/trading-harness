"""The checks every tool must pass. Call this from the tests of the package that owns the tool."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from harness.tools import (
    DEFAULT_TIMEOUT_S,
    Tool,
    ToolError,
    ToolInput,
    ToolInputError,
    ToolResult,
    _call,
)

_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")  # what model APIs accept as a function name


async def assert_tool_contract(tool: Tool, arguments: dict[str, Any] | None = None) -> ToolResult:
    """Fail with an ``AssertionError`` that says what is wrong, or return the tool's result.

    ``arguments`` must be ones that work. The tool runs once, so one that changes something
    needs test storage.
    """
    name = tool.name
    _check(_NAME.fullmatch(name) is not None, f"{name!r} must be lower_snake_case, 64 at most")
    _check(bool(tool.description.strip()), f"{name} has no description")
    _check(tool.timeout_s is None or tool.timeout_s > 0, f"{name} needs a time limit above 0")
    _check(issubclass(tool.input_model, ToolInput), f"{name}'s input model must be a ToolInput")
    json.dumps(tool.input_model.model_json_schema())

    given = arguments or {}
    try:
        await _call(tool, {**given, "not_a_field": 1}, DEFAULT_TIMEOUT_S)
    except ToolInputError:
        pass
    else:
        raise AssertionError(f"{name} must refuse an unknown argument")

    try:
        result: object = await _call(tool, given, DEFAULT_TIMEOUT_S)
    except ToolError as error:
        raise AssertionError(f"{name} failed on arguments that should work: {error}") from error
    except Exception as error:
        raise AssertionError(
            f"{name} let {type(error).__name__} out; an expected failure is a ToolError"
        ) from error
    if not isinstance(result, ToolResult):
        raise AssertionError(f"{name} returned {type(result).__name__}, not a ToolResult")
    _check(bool(result.summary.strip()), f"{name} returned no summary")
    _check(bool(result.source.strip()), f"{name} doesn't say where its figures came from")
    if result.as_of is not None:
        _check(_is_time(result.as_of), f"{name}'s as_of must be an ISO date, or a time with a zone")
    try:
        data = json.dumps(result.data, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise AssertionError(f"{name}'s data is not plain JSON: {error}") from error
    for text in result.untrusted_text:
        _check(json.dumps(text) in data, f"{name}'s untrusted text {text!r} is not in its data")
        _check(text not in result.summary, f"{name} puts untrusted text {text!r} in its summary")
    return result


def _check(passed: bool, problem: str) -> None:
    if not passed:
        raise AssertionError(problem)


def _is_time(text: str) -> bool:
    try:
        date.fromisoformat(text)
        return True
    except ValueError:
        pass  # not a plain date
    try:
        return datetime.fromisoformat(text).tzinfo is not None
    except ValueError:
        return False
