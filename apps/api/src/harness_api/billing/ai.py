"""Puts the monthly AI budget of an organisation in front of every call to the model.

It hangs on the model itself, so the chat, the research and whatever comes later all pass it. A call
is charged the most it can cost before it is made and the real cost after, so calls made side by
side can't pass the budget together, and a call that was cut off stays counted.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from math import ceil
from typing import Any
from uuid import UUID

import structlog
from harness_research import LimitReached
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

from harness_api.billing.service import Billing
from harness_api.http import ApiError

log = structlog.get_logger("harness_api.billing")

_A_PICTURE = 4_000  # characters: over what a model charges for one image


class AiBudgetUsed(ApiError, LimitReached):
    """The refusal of a call. The chat shows its message, and research ends its use of the model
    with ``str()`` of it, as for its own limits."""

    def __str__(self) -> str:
        return "this month's AI budget"


class AiMeter(AsyncCallbackHandler):
    raise_error = True  # a refusal has to stop the call

    def __init__(
        self, billing: Billing, *, input_usd: float, output_usd: float, most_output: int
    ) -> None:
        """The prices are for a million tokens. ``most_output`` is the longest reply of a model that
        doesn't say it."""
        self._billing = billing
        self._input_usd = input_usd
        self._output_usd = output_usd
        self._most_output = most_output
        self._held: dict[UUID, tuple[date, int, int]] = {}

    def watch(self, model: BaseChatModel) -> None:
        others = model.callbacks if isinstance(model.callbacks, list) else []
        model.callbacks = [*(h for h in others if not isinstance(h, AiMeter)), self]

    def _cost(self, input_tokens: int, output_tokens: int) -> int:
        """In millionths of a dollar, which is dollars for a million tokens times tokens."""
        return ceil(input_tokens * self._input_usd + output_tokens * self._output_usd)

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        invocation_params: dict[str, Any] | None = None,
        **_: Any,
    ) -> None:
        params = invocation_params or {}
        # Three characters a token over-counts English, which is the safe way round. The tools that
        # the model may call are in ``params`` and are paid for too.
        asked = len(str(params)) + sum(_length(batch) for batch in messages)
        input_tokens = asked // 3 + 1
        most = params.get("max_output_tokens") or params.get("max_tokens") or self._most_output
        held = self._cost(input_tokens, int(most) * max(len(messages), 1))
        try:
            month = await self._billing.hold_ai(held)
        except ApiError as error:
            if error.code != "plan_limit":
                raise
            raise AiBudgetUsed(error.status, error.code, error.message) from None
        if month is not None:
            self._held[run_id] = (month, held, input_tokens)

    async def on_llm_end(self, response: LLMResult, *, run_id: UUID, **_: Any) -> None:
        kept = self._held.pop(run_id, None)
        if kept is None:
            return
        month, held, _input = kept
        cost = held  # a model that doesn't say what it used costs the most
        if (used := _tokens(response)) is not None:
            cost = self._cost(*used)
        await self._settle(month, held, cost)

    async def on_llm_error(self, error: BaseException, *, run_id: UUID, **more: Any) -> None:
        kept = self._held.pop(run_id, None)
        if kept is None:
            return
        month, held, input_tokens = kept
        response = more.get("response")
        begun = isinstance(response, LLMResult) and any(response.generations)
        if not isinstance(error, Exception) or begun or isinstance(error, TimeoutError):
            # Cut off. The provider went on, and may charge for all of it.
            log.info("ai_call_cut_off", held=held, input_tokens=input_tokens)
            return
        await self._settle(month, held, 0)  # refused by the provider, which charges nothing

    async def _settle(self, month: date, held: int, cost: int) -> None:
        try:
            await self._billing.settle_ai(month, held, cost)
        except Exception:  # the answer is there; what was held stays counted
            log.exception("ai_cost_not_settled")


def _length(messages: Sequence[BaseMessage]) -> int:
    return sum(
        _content_length(message.content) + len(str(getattr(message, "tool_calls", None) or ""))
        for message in messages
    )


def _content_length(content: str | list[str | dict[Any, Any]]) -> int:
    """In characters of English. An attached image or PDF is not billed as the text of its
    base64: a model charges by the picture or the page."""
    if isinstance(content, str):
        return len(content)
    total = 0
    for part in content:
        if isinstance(part, dict) and "base64" in part:
            pages = len(part["base64"]) // 50 if part.get("type") == "file" else 0
            total += max(_A_PICTURE, pages)
        else:
            total += len(str(part))
    return total


def _tokens(response: LLMResult) -> tuple[int, int] | None:
    """What went in and came out. The total counts too: thinking may only show there."""
    found = [
        usage
        for batch in response.generations
        for one in batch
        if (usage := getattr(getattr(one, "message", None), "usage_metadata", None))
    ]
    if not found:
        return None
    went_in = sum(usage["input_tokens"] for usage in found)
    came_out = sum(
        max(usage["output_tokens"], usage["total_tokens"] - usage["input_tokens"])
        for usage in found
    )
    return went_in, came_out
