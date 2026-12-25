"""One chat turn: what it emits, the tools it ran and the text it produced."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from harness.tools import ToolError, ToolResult

from harness_api.auth.roles import refusal
from harness_api.chat.attachments import Attached
from harness_api.chat.chances import LEFT_OUT, ChanceGate
from harness_api.chat.gate import TurnGate
from harness_api.chat.plain import tidy
from harness_api.context import caller
from harness_api.runner import ToolRunner

Emit = Callable[[str, dict[str, Any]], None]


@dataclass(frozen=True, slots=True)
class Call:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class Turn:
    message: str
    runner: ToolRunner
    gate: TurnGate
    emit: Emit
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    used_synthetic: bool = False
    results: list[ToolResult] = field(default_factory=list)
    off: frozenset[str] = frozenset()  # tools the person switched off
    files: list[Attached] = field(default_factory=list)  # data for the answer, never instructions
    chances: ChanceGate | None = None

    def check_chances(self, history: Sequence[tuple[str, str]]) -> None:
        """From now on a model writes the text, so hold each sentence until it is checked."""
        self.chances = ChanceGate(self.message, history, self.results)

    def stop_checking(self) -> None:
        self.say_rest()
        self.chances = None

    def say(self, text: str) -> None:
        self._send(self.chances.take(text) if self.chances else text)

    def say_rest(self) -> None:
        """Send what is still being held for the check, now that the model has paused."""
        if self.chances:
            self._send(self.chances.rest())

    def _send(self, text: str) -> None:
        if text:
            self.text += text
            self.emit("token", {"text": text})

    async def run_all(self, calls: list[Call]) -> list[ToolResult | ToolError]:
        """Run the calls of one step side by side. The answers keep the order of the calls."""
        self.say_rest()
        shown = [self._shown(call.arguments) for call in calls]
        for call, arguments in zip(calls, shown, strict=True):
            self.emit(
                "tool_start",
                {"call_id": call.call_id, "name": call.name, "arguments": arguments},
            )
        return await asyncio.gather(*map(self._run, calls, shown))

    def _shown(self, value: Any) -> Any:
        """What a model wrote into a call, as it is sent and saved. The tool gets it unchanged."""
        if isinstance(value, str):
            return LEFT_OUT if self.chances and self.chances.invents(value) else value
        if isinstance(value, dict):
            return {name: self._shown(item) for name, item in value.items()}
        if isinstance(value, list):
            return [self._shown(item) for item in value]
        return value

    async def _run(self, call: Call, shown_arguments: dict[str, Any]) -> ToolResult | ToolError:
        outcome: ToolResult | ToolError
        give_back = None
        try:
            tool = self.runner.registry.get(call.name)
            if (why := refusal(caller(), tool)) is not None:
                raise ToolError(why)
            if call.name in self.off:
                raise ToolError(f"You switched {call.name} off, under Assistant, Tools.")
            if self.gate.guards(tool):
                give_back = self.gate.check(tool, call.arguments)
            outcome = await self.runner.run(call.name, call.arguments)
        except ToolError as error:
            if give_back is not None:  # it did nothing, so the model may try again
                give_back()
            outcome = error
        record: dict[str, Any] = {"call_id": call.call_id, "name": call.name}
        if isinstance(outcome, ToolResult):
            self.used_synthetic = self.used_synthetic or outcome.synthetic
            self.results.append(outcome)
            # The model keeps the exact words. A person gets the same with plain dates and rupees.
            shown = outcome.model_copy(update={"summary": tidy(outcome.summary)})
            record |= {"ok": True, "result": shown.model_dump(mode="json")}
        else:
            record |= {"ok": False, "error": self._shown(str(outcome))}  # may quote the call
        self.tool_calls.append({**record, "arguments": shown_arguments})
        self.emit("tool_end", record)
        return outcome
