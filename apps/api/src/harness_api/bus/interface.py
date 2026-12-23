"""What a transport must do. ``Consumer`` holds the rules, so both transports share them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, get_args

from harness.events import EventEnvelope

Topic = Literal["orders", "market", "alerts", "jobs"]
TOPICS: tuple[Topic, ...] = get_args(Topic)


@dataclass(frozen=True)
class Message:
    id: str
    data: bytes
    """The event as JSON."""
    tries: int
    """How often it was handed out, this time included."""


@dataclass(frozen=True)
class DeadLetter:
    """A message that a consumer gave up on."""

    id: str
    data: bytes
    consumer: str
    tries: int
    error: str


class Publisher(Protocol):
    async def publish(self, topic: Topic, event: EventEnvelope[Any]) -> None:
        """Returns once the event is stored. After an error, publish the same event again."""


class Bus(Publisher, Protocol):
    async def join(self, topic: Topic, consumer: str) -> None:
        """Start at the oldest message still there. Does nothing for a consumer it knows."""

    async def read(self, topic: Topic, consumer: str, member: str, wait: float) -> Message | None:
        """The next message nobody got yet. Waits up to ``wait`` seconds for one."""

    async def claim(self, topic: Topic, consumer: str, member: str, idle: float) -> Message | None:
        """Take over a message that was handed out over ``idle`` seconds ago and not finished."""

    async def uncount(self, topic: Topic, consumer: str, member: str, message: Message) -> None:
        """This time doesn't count as a try. The message stays handed out to ``member``."""

    async def ack(self, topic: Topic, consumer: str, message: Message) -> None:
        """Finished: never hand it to this consumer again."""

    async def bury(self, topic: Topic, consumer: str, message: Message, error: str) -> None:
        """Move it to the dead letters."""

    async def dead(self, topic: Topic) -> list[DeadLetter]:
        """The dead letters, oldest first."""

    async def replay(self, topic: Topic, letter: DeadLetter) -> None:
        """Send it again, with new tries. Consumers that handled it before skip it."""

    async def close(self) -> None: ...
