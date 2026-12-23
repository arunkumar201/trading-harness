"""Shapes that only the HTTP API has. The rest come from the harness package."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Self

from harness.market import Bar, DataMeta, Instrument
from harness.paper import TradingState
from harness.research import BacktestMetrics, BacktestReport
from harness.tools import ConnectorStatus, Effect, Health, ToolResult
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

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


class LoginRequest(_Body):
    password: SecretStr = Field(min_length=1, max_length=1024)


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


class PriceGap(BaseModel):
    day: date
    status: Literal["waiting", "missing", "failed"]
    detail: str | None


class RejectedPrice(BaseModel):
    line: int
    symbol: str
    reason: str


class DailySourceStatus(BaseModel):
    """One source of daily prices. A session counts from 08:00 IST the next day."""

    source: Literal["sample", "nse", "bse"]
    synthetic: bool
    last_complete_session: date | None
    expected_session: date | None
    late: bool
    gap_count: int
    gaps: list[PriceGap] = Field(description="Newest first, at most 100")
    rows: int
    rejected_rows: int
    rejected: list[RejectedPrice] = Field(description="At most 50, from the last complete session")
    updated_at: datetime | None
    problem: str | None


class DataStatus(BaseModel):
    sources: list[DailySourceStatus]
