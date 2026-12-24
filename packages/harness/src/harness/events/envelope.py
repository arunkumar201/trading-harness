"""The outer shape every event shares, whatever it says."""

from __future__ import annotations

from typing import ClassVar, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.domain import UtcTime

Producer = Literal["market", "core", "api", "worker"]


class Payload(BaseModel):
    """What one event says. A field that a newer sender added is ignored, not refused."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    event_type: ClassVar[str] = ""
    """The event's name and version, such as ``order.accepted.v1``."""


class EventEnvelope[P: Payload](BaseModel):
    """One event. To read one that arrived, use :func:`harness.events.parse`."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    event_id: UUID
    """A consumer records it, and ignores an event it has already handled."""
    type: str
    occurred_at: UtcTime
    producer: Producer
    stream_key: str = Field(min_length=1)
    """What the event is about: an account id, an instrument id, or for events about neither, the
    id of the feed, forecast, alert rule, run or job. Only one writer numbers a stream."""
    sequence: int = Field(ge=1)
    """Rises by one with each event of the same ``stream_key``, so a gap shows a lost event."""
    trace_id: str = Field(min_length=1)
    organisation_id: str = Field(default="default", min_length=1)
    """Whose event it is. A consumer works for that customer and shows it to no other. What is about
    a price or a feed, and an event from before there were several customers, has the default."""
    payload: P

    @model_validator(mode="after")
    def _type_fits_payload(self) -> Self:
        if self.type != self.payload.event_type:
            raise ValueError(
                f"type {self.type!r} doesn't go with a {type(self.payload).__name__} payload"
            )
        return self


__all__ = ["EventEnvelope", "Payload", "Producer"]
