"""Shapes that only the HTTP API has. The rest come from the harness package."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from harness.market import Bar, DataMeta, Instrument
from harness.research import BacktestMetrics, BacktestReport
from harness.tools import ConnectorStatus, Effect, Health, ToolResult
from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class Ready(BaseModel):
    status: Literal["ok", "degraded"]
    checks: ReadyChecks


class ChatMode(BaseModel):
    mode: Literal["gemini", "commands"]
    model: str | None


class ServicesView(BaseModel):
    services: list[ConnectorStatus]
    chat: ChatMode
    live_trading: Literal[False]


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


class KillSwitchRequest(_Body):
    engaged: bool
    reason: str = Field(default="", max_length=200)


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
