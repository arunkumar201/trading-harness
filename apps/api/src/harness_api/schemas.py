"""Shapes that only the HTTP API has. The rest come from the harness package."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Self

from harness.market import Bar, DataMeta, Instrument
from harness.paper import TradingState
from harness.research import BacktestMetrics, BacktestReport
from harness.risk import RiskLimits
from harness.tools import ConnectorStatus, Effect, Health, ToolResult
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from harness_api.context import Role
from harness_api.worldmonitor.normalise import Event


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorBody(BaseModel):
    error: ErrorDetail


class Alive(BaseModel):
    status: Literal["ok"]


class ReadyChecks(BaseModel):
    database: Literal["ok", "down"]
    redis: Literal["ok", "down", "not_configured"]
    books: Literal["ok", "pending", "differences", "unreadable", "unknown"]


class Ready(BaseModel):
    status: Literal["ok", "degraded"]
    checks: ReadyChecks
    detail: str | None = None


class ChatMode(BaseModel):
    mode: Literal["gemini", "commands"]
    model: str | None


class TradingView(BaseModel):
    state: TradingState
    reason: str | None
    books: Literal["ok", "pending", "differences", "unreadable", "unknown"]
    differences: list[str]


class ServicesView(BaseModel):
    services: list[ConnectorStatus]
    chat: ChatMode
    live_trading: Literal[False]
    trading: TradingView


class SessionView(BaseModel):
    required: bool
    authenticated: bool
    role: Role | None
    name: str | None = Field(description="Null for the owner and for scripts.")


class UserView(BaseModel):
    name: str
    role: Role
    created_at: datetime


class UserList(BaseModel):
    users: list[UserView]


class ToolView(BaseModel):
    name: str
    description: str
    effect: Effect
    connector: str
    input_schema: dict[str, Any]


class ToolList(BaseModel):
    tools: list[ToolView]


class InstrumentList(BaseModel):
    instruments: list[Instrument]
    meta: DataMeta


class BarSeries(BaseModel):
    symbol: str
    bars: list[Bar]
    meta: DataMeta


class EventsMeta(BaseModel):
    source: str
    as_of: str | None
    health: Health
    detail: str


class EventList(BaseModel):
    events: list[Event]
    meta: EventsMeta


class BacktestRun(BaseModel):
    id: str
    created_at: datetime
    report: BacktestReport


class BacktestRunSummary(BaseModel):
    id: str
    created_at: datetime
    strategy: str
    metrics: BacktestMetrics
    synthetic: bool


class BacktestRunList(BaseModel):
    runs: list[BacktestRunSummary]


class ChatToolCall(BaseModel):
    call_id: str
    name: str
    arguments: dict[str, Any]
    ok: bool
    result: ToolResult | None = None
    error: str | None = None


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    tool_calls: list[ChatToolCall]
    created_at: datetime


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]


class ConversationView(BaseModel):
    id: str
    title: str
    messages: list[ChatMessage]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolRunRequest(_Body):
    arguments: dict[str, Any] = Field(default_factory=dict)


def _user_name(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


UserName = Annotated[
    str,
    BeforeValidator(_user_name),
    Field(pattern=r"^[a-z0-9][a-z0-9._-]*$", max_length=32),
]


def _long_enough(value: SecretStr) -> SecretStr:
    if len(value.get_secret_value()) < 12:
        raise ValueError("a password needs at least 12 characters")
    return value


NewPassword = Annotated[SecretStr, Field(max_length=1024), AfterValidator(_long_enough)]


class LoginRequest(_Body):
    # Any text, so that a wrong name gets the same answer as a wrong password.
    name: Annotated[str, BeforeValidator(_user_name)] | None = Field(default=None, max_length=200)
    password: SecretStr = Field(min_length=1, max_length=1024)


class NewUserRequest(_Body):
    name: UserName
    role: Role
    password: NewPassword


class UserChangeRequest(_Body):
    role: Role | None = None
    password: NewPassword | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.role is None and self.password is None:
            raise ValueError("give a role or a password")
        return self


class LimitsRequest(_Body):
    """The whole set of limits, with the ``version`` they were edited from."""

    limits: RiskLimits
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give a reason")
        return value.strip()

    @field_validator("limits")
    @classmethod
    def _all_of_them(cls, value: RiskLimits) -> RiskLimits:
        # One left out would quietly go back to its default.
        if missing := sorted(set(RiskLimits.model_fields) - value.model_fields_set):
            raise ValueError(f"send every limit; missing: {', '.join(missing)}")
        return value


PlainName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,40}$")]
Share = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class LayoutChart(_Body):
    """How the chart looks. Null keeps what is on the screen."""

    timeframe: Literal["1m", "5m", "15m", "1h", "1d", "1w"] | None
    style: Literal["candles", "line"] | None
    indicators: dict[PlainName, bool] = Field(max_length=50)


class Layout(_Body):
    """A saved screen. It holds no stock, watchlist or order.

    ``panels`` may name one that this version doesn't have: the screen skips it and says so. Raise
    ``version`` when an old reader would get a new layout wrong.
    """

    version: Literal[1]
    name: str = Field(min_length=1, max_length=60, pattern=r"^\S([^\p{Cc}]*\S)?$")
    panels: list[PlainName] = Field(max_length=50)
    sizes: dict[PlainName, dict[PlainName, Share]] = Field(
        max_length=20, description="Percent of a group that each of its parts takes."
    )
    chart: LayoutChart

    @field_validator("sizes")
    @classmethod
    def _few_parts(cls, value: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        if any(len(parts) > 20 for parts in value.values()):
            raise ValueError("a group has at most 20 parts")
        return value


class LayoutList(BaseModel):
    layouts: list[Layout]


class KillSwitchRequest(_Body):
    engaged: bool
    reason: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _say_why(self) -> Self:
        if not self.engaged and not self.reason.strip():
            raise ValueError("give a reason for allowing trading again")
        return self


class TradingStateRequest(_Body):
    state: TradingState
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("give a reason")
        return value.strip()


class ChatRequest(_Body):
    conversation_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=8000)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("write something first")
        return value
