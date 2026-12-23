"""Runs the API or the worker inside a drill container, with stand-ins for what a drill breaks.

``python /drill/stand_ins.py api|worker``. It is never part of the app's image.

- A file at ``FEED_STOPPED`` stops the sample price feed.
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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from harness_api import services, worker
from harness_api.app import create_app
from harness_api.db import PaperAccountRow
from harness_api.paper import PaperService
from harness_api.settings import Settings
from harness_market.providers import SampleSource
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sqlalchemy import update

FEED_STOPPED = Path("/tmp/feed-stopped")  # noqa: S108 - inside the drill's own container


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


def no_version_check() -> None:
    """Saves the account over whatever is there, as if no other process could have written."""
    save = PaperService._save

    async def blind(
        self: PaperService, session: Any, version: int, before: Any, after: Any
    ) -> bool:
        if before is None:
            return await save(self, session, version, before, after)
        await session.execute(
            update(PaperAccountRow)
            .where(PaperAccountRow.id == self.account_id)
            .values(version=version + 1, state=after, updated_at=datetime.now(UTC))
        )
        return True

    PaperService._save = blind  # type: ignore[method-assign]


PLANTS = {"no-version-check": no_version_check}


def main(role: str) -> None:
    stoppable_feed()
    if plant := os.environ.get("DRILL_PLANT"):
        PLANTS[plant]()
    overrides = services.Overrides
    if seconds := os.environ.get("DRILL_AI_SECONDS"):
        model = SlowModel(seconds=float(seconds))

        def overrides(**kwargs: Any) -> services.Overrides:  # type: ignore[misc]
            return services.Overrides(chat_model=model, **kwargs)

    if role == "worker":
        worker.Overrides = overrides  # type: ignore[misc]
        asyncio.run(worker.main())
    else:
        app = create_app(Settings(), overrides())
        uvicorn.run(app, host="0.0.0.0", port=8000, access_log=False)  # noqa: S104


if __name__ == "__main__":
    main(sys.argv[1])
