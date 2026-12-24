"""Shapes of the notification and webhook routes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Self

from harness_monitoring.notify.base import Severity
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

from harness_api.notify.texts import Kind
from harness_api.notify.webhooks import EVENTS


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NotificationView(BaseModel):
    id: str
    seq: int = Field(description="Grows with each one. For `before` and `after`.")
    type: str = Field(description="The event behind it, such as `order.filled.v1`.")
    kind: Kind
    severity: Severity
    title: str
    body: str = Field(description="Plain text. It may quote a company or a headline.")
    instrument_id: str | None
    ref_id: str | None = Field(description="Id of the order, the alert's firing or the webhook.")
    is_sample: bool
    at: datetime = Field(description="When it happened.")
    read_at: datetime | None


class NotificationPage(BaseModel):
    notifications: list[NotificationView]
    unread: int
    next: int | None = Field(description="`before` of the next page. Null: this is the last one.")


class Unread(BaseModel):
    unread: int


class ReadRequest(_Body):
    """One of the two."""

    ids: list[Annotated[str, Field(max_length=32)]] | None = Field(
        default=None, min_length=1, max_length=100
    )
    up_to: int | None = Field(
        default=None, ge=0, le=2**62, description="All with this `seq` or a lower one."
    )

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.ids is None) == (self.up_to is None):
            raise ValueError("Give either ids or up_to.")
        return self


def _known(name: str) -> str:
    if name not in EVENTS:
        raise ValueError("There is no such event.")
    return name


Events = Annotated[
    list[Annotated[str, AfterValidator(_known)]], Field(min_length=1, max_length=len(EVENTS))
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]


class WebhookEvent(BaseModel):
    type: str
    about: str


class WebhookView(BaseModel):
    id: str
    name: str
    host: str = Field(description="Of the address. The rest is never shown again.")
    events: list[str]
    enabled: bool
    created_at: datetime
    failing_since: datetime | None = Field(description="Null while messages arrive.")
    stopped: str | None = Field(description="Why the app itself switched it off.")


class WebhookList(BaseModel):
    available: bool = Field(description="Whether this server can keep the keys of a webhook.")
    most: int
    events: list[WebhookEvent] = Field(description="What a webhook may ask for.")
    webhooks: list[WebhookView]


class NewWebhook(WebhookList):
    id: str
    signing_key: str = Field(description="Signs each message. It can't be shown again.")


class WebhookKey(BaseModel):
    signing_key: str = Field(description="It can't be shown again.")


class WebhookTest(BaseModel):
    delivery_id: str


class WebhookRequest(_Body):
    url: SecretStr = Field(max_length=2000, description="https:// and on the public internet.")
    events: Events
    name: Name = ""


class WebhookChange(_Body):
    enabled: bool | None = None
    events: Events | None = None
    name: Name | None = None


class KeyRequest(_Body):
    end_old_now: bool = Field(
        default=False, description="For a key that got out. Otherwise both sign for a day."
    )


class WebhookTry(BaseModel):
    at: datetime
    status: int | None = Field(description="Of the answer. Null when none came.")
    error: str | None
    ms: int


class WebhookDelivery(BaseModel):
    id: str
    seq: int
    event_id: str = Field(description="The `webhook-id` of the message.")
    type: str
    status: Literal["waiting", "delivered", "failed"]
    attempts: int
    error: str | None
    tries: list[WebhookTry]
    created_at: datetime
    next_at: datetime | None
    finished_at: datetime | None
    body: dict[str, Any] = Field(description="What was sent.")


class WebhookDeliveries(BaseModel):
    deliveries: list[WebhookDelivery]
    next: int | None
