"""The one seam to a language model. Gemini today, a fake in tests, anything else later."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class Reply:
    """What a model said and what it cost. Token counts are None when it doesn't say."""

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Model(Protocol):
    name: str

    async def complete(self, system: str, prompt: str) -> Reply: ...


class LangChainModel:
    """Any LangChain chat model. Build it with ``max_output_tokens`` set to the run's limit."""

    def __init__(self, chat: BaseChatModel, name: str) -> None:
        self._chat = chat
        self.name = name

    async def complete(self, system: str, prompt: str) -> Reply:
        message = await self._chat.ainvoke([SystemMessage(system), HumanMessage(prompt)])
        usage = getattr(message, "usage_metadata", None) or {}
        return Reply(str(message.text), usage.get("input_tokens"), usage.get("output_tokens"))


def parse_json[T: BaseModel](text: str, shape: type[T]) -> T:
    """The JSON object in a model's reply, which may sit inside a code fence."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the reply")
    return shape.model_validate(json.loads(text[start : end + 1]))
