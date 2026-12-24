"""Runs chat turns: loads history, streams events, enforces limits and saves both messages."""

from __future__ import annotations

import asyncio
from collections.abc import (
    AsyncGenerator,
    Awaitable,
    Callable,
    Coroutine,
    Mapping,
    Sequence,
)
from typing import Any

import orjson
import structlog

from harness_api.chat.agent import Agent
from harness_api.chat.attachments import AttachmentStore
from harness_api.chat.commands import is_command, run_command
from harness_api.chat.gate import TurnGate
from harness_api.chat.turn import Turn
from harness_api.context import act_for_chat
from harness_api.db import is_database_down
from harness_api.http import DATABASE_DOWN, ApiError
from harness_api.runner import ToolRunner
from harness_api.store import ConversationStore

log = structlog.get_logger("harness_api.chat")

HEARTBEAT_SECONDS = 15.0
_HISTORY_CHARS = 4000
FAILED = "The assistant ran into a problem. Try again in a moment."

STOPPED = "This answer was stopped before it was finished."
SWITCHED_OFF = "AI chat was switched off, so this answer was stopped before it was finished."
_LOOK_SECONDS = 0.5
NOT_READ = "Your files are saved with this chat, but I did not read them: no AI model is connected."
NOT_READ_BY_COMMANDS = "Your files are saved with this chat, but a command does not read them."
ONLY_FILES = "See the attached files."
"""What the web app sends as the message when a person adds files and writes nothing."""
_ORDER_TOOLS = frozenset({"draft_paper_order", "place_paper_order", "cancel_paper_order"})

Item = tuple[str, dict[str, Any]]
Facts = Callable[[], Awaitable[Mapping[str, str]]]


class _SwitchedOff(Exception):
    """AI chat was turned off while it was answering."""


async def _nothing() -> Mapping[str, str]:
    return {}


async def _all_on() -> frozenset[str]:
    return frozenset()


def encode(event: str, data: dict[str, Any]) -> bytes:
    return b"event: " + event.encode() + b"\ndata: " + orjson.dumps(data) + b"\n\n"


class ChatService:
    def __init__(
        self,
        store: ConversationStore,
        runner: ToolRunner,
        agent: Agent | None,
        *,
        agent_on: Callable[[], bool] = lambda: True,
        total_timeout: float,
        history_messages: int,
        names: Facts = _nothing,
        own_agent: Callable[[frozenset[str]], Awaitable[Agent | None]] | None = None,
        tools_off: Callable[[], Awaitable[frozenset[str]]] = _all_on,
        files: AttachmentStore,
    ) -> None:
        self.files = files
        self._own_agent = own_agent
        self._tools_off = tools_off
        self._store = store
        self._runner = runner
        self._agent = agent
        self._agent_on = agent_on
        self._timeout = total_timeout
        self._history = history_messages
        self._names = names
        self._saving: set[asyncio.Task[str]] = set()

    async def stream(
        self,
        conversation_id: str | None,
        message: str,
        *,
        retry: bool = False,
        replaces: str | None = None,
        attachment_ids: Sequence[str] = (),
    ) -> AsyncGenerator[bytes]:
        """One turn as server-sent events. Closing the stream early stops the turn.

        ``retry`` puts this answer in place of the last one, if that was to the same question.
        ``replaces`` does so for an edited question: the text that the last one had."""
        queue: asyncio.Queue[Item | None] = asyncio.Queue()
        task = asyncio.create_task(
            self._turn(
                conversation_id,
                message,
                queue,
                replaces or (message if retry else None),
                list(attachment_ids),
            )
        )
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield b": still working\n\n"  # keeps proxies from closing a quiet stream
                    continue
                if item is None:
                    return
                yield encode(*item)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _turn(
        self,
        conversation_id: str | None,
        message: str,
        queue: asyncio.Queue[Item | None],
        dropped: str | None,
        attachment_ids: list[str],
    ) -> None:
        def emit(event: str, data: dict[str, Any]) -> None:
            queue.put_nowait((event, data))

        turn: Turn | None = None
        failure: str | None = None
        try:
            if conversation_id is None:
                conversation_id = await self._store.create(_title(message))
            act_for_chat(conversation_id)
            emit("conversation", {"id": conversation_id})
            if dropped is not None:
                kept = await self._store.drop_last_turn(conversation_id, dropped)
                attachment_ids = list(dict.fromkeys([*kept, *attachment_ids]))
            history = await self._store.history(conversation_id, self._history)
            asked = await self._store.add_message(conversation_id, "user", message)
            files = await self.files.send(attachment_ids, asked)
            turn = Turn(message, self._runner, await self._gate(message), emit)
            turn.off = await self._tools_off()
            turn.files = files
            async with asyncio.timeout(self._timeout):
                await self._answer(turn, history)
        except TimeoutError:
            failure = f"This took longer than {self._timeout:g} seconds, so I stopped."
        except _SwitchedOff:
            failure = SWITCHED_OFF
        except asyncio.CancelledError:
            if turn is not None:  # said in the saved chat, so half an answer can't pass for a whole
                failure = STOPPED
            raise
        except Exception as error:
            if is_database_down(error):
                failure = DATABASE_DOWN
            elif isinstance(error, ApiError) and error.code == "plan_limit":
                failure = error.message  # the AI budget ran out while it was answering
            else:
                log.exception("chat_turn_failed")
                failure = FAILED
        finally:
            # Also when the person closed the page: what was said and done stays in the history.
            message_id = await self._save(conversation_id, turn, failure)
            if failure is None and message_id is not None:
                emit("done", {"message_id": message_id})
            else:
                emit("error", {"message": failure or FAILED})
            queue.put_nowait(None)

    async def _save(
        self, conversation_id: str | None, turn: Turn | None, failure: str | None
    ) -> str | None:
        if conversation_id is None or turn is None:
            return None
        text = turn.text if failure is None else f"{turn.text}\n\n{failure}".strip()
        if not text and not turn.tool_calls:
            return None
        # A task of its own: when a person leaves, the server cancels this turn again and again
        # until it ends, so waiting for the save here would cancel the save too.
        saving = asyncio.create_task(
            self._store.add_message(conversation_id, "assistant", text, turn.tool_calls)
        )
        self._saving.add(saving)
        saving.add_done_callback(self._saved)
        try:
            return await asyncio.shield(saving)
        except Exception:
            return None  # logged by _saved, which also runs when nobody waits any more

    def _saved(self, saving: asyncio.Task[str]) -> None:
        self._saving.discard(saving)
        if not saving.cancelled() and (error := saving.exception()) is not None:
            log.error("chat_save_failed", exc_info=error)

    async def keeps(self, conversation_id: str, question: str) -> bool:
        """Whether the answer to ``question``, if it is the last, has to stay: it made a draft or
        a suggestion that may have been used, or it ran an order tool."""
        last = await self._store.last_turn(conversation_id)
        if last is None or last[0] != question:
            return False
        return any(name in _ORDER_TOOLS or name.startswith("propose_") for name in last[1])

    def asks_the_model(self, message: str) -> bool:
        return self._agent is not None and self._agent_on() and not is_command(message)

    async def _answer(self, turn: Turn, history: list[tuple[str, str]]) -> None:
        # Commands also work next to the agent: they are quicker and need no model call.
        if self._agent is None or not self.asks_the_model(turn.message):
            if turn.files:
                turn.say(NOT_READ if self._agent is None else NOT_READ_BY_COMMANDS)
                if turn.message == ONLY_FILES:
                    return
                turn.say("\n\n")
            await run_command(turn, [text for _, text in history])
        else:
            agent = await self._own_agent(turn.off) if self._own_agent else None
            said = [(role, text[:_HISTORY_CHARS]) for role, text in history]
            await self._while_on((agent or self._agent).run(turn, said))

    async def _while_on(self, answering: Coroutine[Any, Any, None]) -> None:
        """An answer may take minutes and many calls, so turning AI chat off ends it at once."""
        task = asyncio.create_task(answering)
        try:
            while not (await asyncio.wait({task}, timeout=_LOOK_SECONDS))[0]:
                if not self._agent_on():
                    raise _SwitchedOff
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _gate(self, message: str) -> TurnGate:
        return TurnGate(message, await self._names())


def _title(message: str) -> str:
    line = " ".join(message.split())
    return line if len(line) <= 60 else line[:59].rstrip() + "…"
