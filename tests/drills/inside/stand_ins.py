"""Runs one of the four processes in a drill, with stand-ins for what a drill breaks.

``python stand_ins.py api|core|market|worker``. It is never part of the app's image.

- A file at ``DRILL_FEED_STOPPED`` stops the sample price feed.
- ``DRILL_AI_SECONDS`` adds a made-up AI model that takes that long for each reply and then says
  it used ten million tokens.
- ``DRILL_PLANT`` removes one protection, to show that its drill notices.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import uvicorn
from harness_api import services
from harness_api.app import create_app
from harness_api.core import service as core
from harness_api.core.lease import Lease
from harness_api.market import __main__ as market
from harness_api.runtime import run
from harness_api.settings import Settings
from harness_api.worker import __main__ as worker
from harness_market.providers import SampleSource
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

FEED_STOPPED = Path(os.environ.get("DRILL_FEED_STOPPED", "/tmp/feed-stopped"))  # noqa: S108


class SlowModel(BaseChatModel):
    seconds: float
    max_output_tokens: int | None = None

    @property
    def _llm_type(self) -> str:
        return "drill"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> SlowModel:
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise NotImplementedError

    async def _agenerate(
        self, messages: list[BaseMessage], *args: Any, **kwargs: Any
    ) -> ChatResult:
        await asyncio.sleep(self.seconds)
        usage = {"input_tokens": 100, "output_tokens": 10_000_000, "total_tokens": 10_000_100}
        # As a researcher it cites the first source it was given. Anything else is an empty reply.
        found = re.search(r'"id": "([^"]+)"', str(messages[-1].content))
        claims = [{"text": "A drill claim.", "sources": [found[1]]}] if found else []
        reply = AIMessage(content=json.dumps({"claims": claims}), usage_metadata=usage)
        return ChatResult(generations=[ChatGeneration(message=reply)])


def stoppable_feed() -> None:
    stream = SampleSource.stream

    async def stoppable(self: SampleSource, instruments: Any) -> AsyncIterator[Any]:
        async for tick in stream(self, instruments):
            while FEED_STOPPED.exists():  # noqa: ASYNC110, ASYNC240 - another process
                await asyncio.sleep(0.2)
            yield tick

    SampleSource.stream = stoppable  # type: ignore[method-assign]


def no_lease() -> None:
    """Every core takes the account, as if nobody else could have it."""

    async def take(self: Lease) -> bool:
        self.token = 1
        return True

    async def allow(self: Lease, *_: Any) -> None:
        pass

    Lease.try_take = take  # type: ignore[method-assign]
    Lease.renew = Lease.fence = allow  # type: ignore[assignment, method-assign]
    Lease.holds = lambda self: self.token is not None  # type: ignore[method-assign]


PLANTS = {"no-lease": no_lease}


def main(role: str) -> None:
    stoppable_feed()
    if plant := os.environ.get("DRILL_PLANT"):
        PLANTS[plant]()
    overrides = services.Overrides
    if seconds := os.environ.get("DRILL_AI_SECONDS"):
        model = SlowModel(seconds=float(seconds))

        def overrides(**kwargs: Any) -> services.Overrides:  # type: ignore[misc]
            return services.Overrides(chat_model=model, **kwargs)

    settings = Settings()
    if role == "core":
        sys.exit(asyncio.run(core.main()))
    if role == "market":
        run("market", market.work, settings, settings.market_port)
    if role == "worker":
        worker.Overrides = overrides  # type: ignore[misc]
        run("worker", worker.work, settings, settings.worker_port)
    host, port = os.environ.get("DRILL_API_ADDRESS", "0.0.0.0:8000").split(":")
    uvicorn.run(create_app(settings, overrides()), host=host, port=int(port), access_log=False)


if __name__ == "__main__":
    main(sys.argv[1])
