"""One tool interface for the chat agent and the API.

Each tool has a name, a description, an input model and a handler. ``harness_bridge`` turns the
list into a connector of the app's tool registry. Nothing here can touch an order. Saving a
forecast is not a tool either: only the prediction engine may do that, through
``MonitoringService.record_forecast``, so that a chat can't add to the track record.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .alerts.rules import (
    AlertSpec,
    DailyLoss,
    EventMatch,
    ForecastChange,
    InstrumentId,
    Interval,
    VolumeJump,
    works_on_closes,
)
from .alerts.store import AlertExpiredError, AlertLimitError, StoredRule, UnknownAlertError
from .forecasts.ledger import StoredForecast, UnknownForecastError
from .forecasts.model_state import ModelState
from .forecasts.models import Decision
from .forecasts.scorecard import ScorecardFilter
from .notify.inapp import IN_APP, InboxItem
from .service import MonitoringService

Id = Annotated[str, Field(min_length=1, max_length=200)]
Limit = Annotated[int, Field(ge=1, le=200)]
Seq = Annotated[int, Field(ge=0, le=2**63 - 1)]
"""A row number. The bound is SQLite's largest integer."""


class MonitoringToolError(Exception):
    """An expected failure. The message is safe to show."""


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NoInput(Input):
    pass


class ListAlertsInput(Input):
    status: Literal["active", "paused", "done", "archived"] | None = None
    instrument_id: InstrumentId | None = None
    limit: Limit = 50


class AlertIdInput(Input):
    alert_id: Id


class SetAlertInput(AlertIdInput):
    enabled: bool = Field(description="false pauses the alert, true switches it on again")


class ListNotificationsInput(Input):
    unread_only: bool = False
    before_seq: Seq | None = None
    limit: Limit = 50


class MarkReadInput(Input):
    notification_ids: tuple[Id, ...] = Field(min_length=1, max_length=200)


class ListForecastsInput(Input):
    instrument_id: InstrumentId | None = None
    decision: Decision | None = None
    model_version: Id | None = None
    is_open: bool | None = Field(default=None, description="true: the horizon hasn't ended")
    is_sample: bool | None = None
    before_seq: Seq | None = None
    limit: Limit = 50


class ForecastIdInput(Input):
    forecast_id: Id


class AuditInput(Input):
    object_id: Id | None = None
    before_seq: Seq | None = None
    limit: Limit = 50


@dataclass(frozen=True, slots=True)
class ToolOutput:
    summary: str
    """One or two plain sentences."""
    data: dict[str, Any] = field(default_factory=dict)
    is_sample: bool = False


@dataclass(frozen=True, slots=True)
class MonitoringTool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[Any, str], ToolOutput]
    """Takes the parsed input and the actor, for the audit log. Blocking: run it in a thread."""
    changes_state: bool = False


class MonitoringTools:
    def __init__(
        self,
        service: MonitoringService,
        *,
        not_fed: Mapping[str, str] | None = None,
        hidden: Callable[[], Collection[str]] = tuple,
        closes_only: bool = False,
    ) -> None:
        """``hidden`` gives the subjects (``notify.subjects``) that whoever calls doesn't want in
        the app. ``not_fed`` maps each trigger kind that the app sends no data for to what is
        missing. ``closes_only`` says that alerts get each day's close and no live prices. An alert
        that could never fire is refused by ``create_alert``."""
        self._service = service
        self._closes_only = closes_only
        self._not_fed = not_fed or {}
        self._hidden = hidden
        self.all: tuple[MonitoringTool, ...] = (
            MonitoringTool(
                "create_alert",
                "Create an alert on a price level, a percent move, a volume jump, a technical"
                " indicator, a company announcement, news, a stopped price feed, the day's loss or"
                " a changed forecast. It only notifies; it never places an order. Instruments look"
                " like NSE:RELIANCE.",
                AlertSpec,
                self._create,
                changes_state=True,
            ),
            MonitoringTool(
                "list_alerts", "List alerts, newest first.", ListAlertsInput, self._list
            ),
            MonitoringTool(
                "set_alert_enabled",
                "Pause an alert or switch it on again.",
                SetAlertInput,
                self._set_enabled,
                changes_state=True,
            ),
            MonitoringTool(
                "delete_alert",
                "Delete an alert. Its past notifications stay.",
                AlertIdInput,
                self._delete,
                changes_state=True,
            ),
            MonitoringTool(
                "list_notifications",
                "List in-app notifications, newest first.",
                ListNotificationsInput,
                self._notifications,
            ),
            MonitoringTool(
                "mark_notifications_read",
                "Mark in-app notifications as read.",
                MarkReadInput,
                self._mark_read,
                changes_state=True,
            ),
            MonitoringTool(
                "list_forecasts",
                "List saved forecasts, newest first, rejected ones included.",
                ListForecastsInput,
                self._forecasts,
            ),
            MonitoringTool(
                "get_forecast",
                "One forecast with its thesis status, every thesis change, and the real result.",
                ForecastIdInput,
                self._forecast,
            ),
            MonitoringTool(
                "get_forecast_scorecard",
                "How forecasts compared with real results: hit rate, calibration, drawdown and"
                " results by market regime.",
                ScorecardFilter,
                self._scorecard,
            ),
            MonitoringTool(
                "list_model_states",
                "Whether each forecast model is healthy, on watch or must not be used, and why,"
                " with the numbers from the day it last changed."
                " Only a person can allow a stopped model again, and not with a tool.",
                NoInput,
                self._models,
            ),
            MonitoringTool(
                "list_audit_log",
                "Who changed what, newest first.",
                AuditInput,
                self._audit,
            ),
        )
        self._by_name = {tool.name: tool for tool in self.all}

    def call(self, name: str, arguments: dict[str, Any], *, actor: str) -> ToolOutput:
        """Check the input and run a tool. Every expected failure is a ``MonitoringToolError``."""
        tool = self._by_name.get(name)
        if tool is None:
            raise MonitoringToolError(f"There is no tool named {name}.")
        try:
            # As JSON, so that text such as "1500.50" or a date is read the way an API reads it.
            parsed = tool.input_model.model_validate_json(json.dumps(arguments))
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in error.errors()
            )
            raise MonitoringToolError(f"{name} can't use this input: {problems}") from error
        return self.run(tool, parsed, actor=actor)

    def run(self, tool: MonitoringTool, parsed: BaseModel, *, actor: str) -> ToolOutput:
        """Run a tool on input that is already checked."""
        try:
            return tool.handler(parsed, actor)
        except (
            UnknownAlertError,
            UnknownForecastError,
            AlertLimitError,
            AlertExpiredError,
        ) as error:
            text = str(error)
            raise MonitoringToolError(f"{text[0].upper()}{text[1:]}.") from error

    # --- alerts

    def _create(self, spec: AlertSpec, actor: str) -> ToolOutput:
        if missing := self._not_fed.get(spec.trigger.kind):
            raise MonitoringToolError(
                f"That alert could never fire: this app gives alerts no {missing}."
            )
        if (
            isinstance(spec.trigger, EventMatch)
            and spec.instrument_id
            and not spec.instrument_id.startswith("NSE:")
        ):
            raise MonitoringToolError(
                "That alert could never fire: announcements and news are linked to NSE shares only."
            )
        if (
            isinstance(spec.trigger, ForecastChange)
            and spec.instrument_id
            and not spec.instrument_id.startswith("NSE:")
        ):
            raise MonitoringToolError(
                "That alert could never fire: forecasts are made for NSE shares only."
            )
        # News, the account and forecasts need no price.
        needs_price = not isinstance(spec.trigger, EventMatch | DailyLoss | ForecastChange)
        if self._closes_only and needs_price and not works_on_closes(spec.trigger):
            raise MonitoringToolError(
                "That alert could never fire: this app checks prices once a day, on the close."
                " Use a price level, a move from the previous close, or a volume jump with the"
                " interval 1d."
            )
        if self._closes_only and spec.instrument_id and not spec.instrument_id.startswith("NSE:"):
            raise MonitoringToolError(
                "That alert could never fire: the daily prices hold NSE shares only."
            )
        if (
            not self._closes_only
            and isinstance(spec.trigger, VolumeJump)
            and spec.trigger.interval is Interval.D1
        ):
            raise MonitoringToolError(
                "That alert could never fire: on live prices a volume jump looks at bars of 1m, 5m"
                " or 15m."
            )
        known = {c.name: c.enabled for c in self._service.channels}
        if "channels" not in spec.model_fields_set:
            # Someone who set up a channel wants alerts there. The inbox is always one of them.
            spec = spec.model_copy(update={"channels": tuple(c for c, on in known.items() if on)})
        unknown = [c for c in spec.channels if c not in known]
        if unknown:
            raise MonitoringToolError(f"There is no channel named {', '.join(unknown)}.")
        if spec.expires_at is not None and spec.expires_at <= self._service.clock.now():
            raise MonitoringToolError("That end time has already passed.")
        rule = self._service.alerts.create(spec, actor)
        off = [c for c in spec.channels if not known[c]]
        note = f" {', '.join(off)} isn't set up yet, so nothing goes there." if off else ""
        if IN_APP not in spec.channels and len(off) == len(spec.channels):
            note += " Add in_app to see it in the app."
        return ToolOutput(f"The alert “{spec.name}” is on.{note}", {"alert": self._rule_data(rule)})

    def _list(self, query: ListAlertsInput, actor: str) -> ToolOutput:
        rules = self._service.alerts.list(
            status=query.status, instrument_id=query.instrument_id, limit=query.limit
        )
        return ToolOutput(_count(rules, "alert"), {"alerts": [self._rule_data(r) for r in rules]})

    def _set_enabled(self, query: SetAlertInput, actor: str) -> ToolOutput:
        store = self._service.alerts
        change = store.resume if query.enabled else store.pause
        rule = change(query.alert_id, actor)
        return ToolOutput(
            f"The alert “{rule.spec.name}” is {rule.status}.", {"alert": self._rule_data(rule)}
        )

    def _delete(self, query: AlertIdInput, actor: str) -> ToolOutput:
        rule = self._service.alerts.require(query.alert_id)
        self._service.alerts.archive(query.alert_id, actor)
        return ToolOutput(f"The alert “{rule.spec.name}” is deleted.")

    def _rule_data(self, rule: StoredRule) -> dict[str, Any]:
        sample = self._service.alerts.state(rule.rule_id, rule.revision, is_sample=True)
        return {
            "id": rule.rule_id,
            "status": rule.status,
            "created_at": _iso(rule.created_at),
            # Sample prices never end an alert, so its status alone would say that it still waits.
            "fired_on_sample": sample is not None and sample.episode > 0,
            **rule.spec.model_dump(mode="json"),
        }

    # --- notifications

    def _notifications(self, query: ListNotificationsInput, actor: str) -> ToolOutput:
        hidden = self._hidden()
        items = self._service.inbox.list(
            unread_only=query.unread_only,
            limit=query.limit,
            before_seq=query.before_seq,
            hidden=hidden,
        )
        return ToolOutput(
            _count(items, "notification"),
            {
                "notifications": [notification_data(i) for i in items],
                "unread": self._service.inbox.unread_count(hidden=hidden),
            },
            is_sample=any(i.notification.is_sample for i in items),
        )

    def _mark_read(self, query: MarkReadInput, actor: str) -> ToolOutput:
        changed = self._service.inbox.mark_read(query.notification_ids)
        return ToolOutput(f"Marked {changed} as read.", {"changed": changed})

    # --- forecasts

    def _forecasts(self, query: ListForecastsInput, actor: str) -> ToolOutput:
        found = self._service.forecasts.list(**dict(query))
        return ToolOutput(
            _count(found, "forecast"),
            {"forecasts": [_forecast_data(f) for f in found]},
            is_sample=any(f.forecast.is_sample for f in found),
        )

    def _forecast(self, query: ForecastIdInput, actor: str) -> ToolOutput:
        stored = self._service.forecasts.require(query.forecast_id)
        outcome = self._service.latest_outcome(query.forecast_id)
        status = self._service.theses.status(query.forecast_id)
        changes = [
            {
                "status": c.status,
                "at": _iso(c.at),
                "reason": c.reason,
                "detail": c.detail,
            }
            for c in self._service.theses.history(query.forecast_id)
        ]
        data = {
            "forecast": _forecast_data(stored),
            "thesis_status": status,
            "thesis_changes": changes,
            "outcome": None if outcome is None else outcome.model_dump(mode="json"),
        }
        result = "no result yet"
        if outcome is not None:
            result = "no result could be worked out"
            if outcome.measurement is not None:
                result = f"the real return was {outcome.measurement.actual_return:+.2%}"
        symbol = stored.forecast.instrument_id
        return ToolOutput(
            f"A {stored.forecast.direction.value} forecast for {symbol} to {stored.target_day}:"
            f" {result}. Thesis: {status.replace('_', ' ')}.",
            data,
            is_sample=stored.forecast.is_sample,
        )

    def _scorecard(self, query: ScorecardFilter, actor: str) -> ToolOutput:
        card = self._service.scorecards.score(query)
        s = card.overall
        if s.hit_rate is None:
            text = "No forecast has a result yet."
        else:
            text = f"{s.hit_rate:.0%} of {s.n} scored forecasts were right."
            if not s.enough_data:
                text += " That is too few to judge the model."
        return ToolOutput(
            text, {"scorecard": card.model_dump(mode="json")}, is_sample=query.is_sample
        )

    def _models(self, query: NoInput, actor: str) -> ToolOutput:
        found = self._service.models.list()
        rows = [
            {
                "model_version": m.key.model_version,
                "horizon_sessions": m.key.horizon_sessions,
                "is_sample": m.key.is_sample,
                "state": m.state.value,
                "since": _iso(m.at),
                "changed_by": m.actor,
                "reason": m.reason,
                "measures_then": m.measures,
            }
            for m in found
        ]
        stopped = sum(m.state is ModelState.STOP_USING for m in found)
        return ToolOutput(
            f"{_count(rows, 'model state')} {stopped} must not be used.",
            {"models": rows},
            is_sample=any(m.key.is_sample for m in found),
        )

    def _audit(self, query: AuditInput, actor: str) -> ToolOutput:
        entries = self._service.audit.entries(
            object_id=query.object_id, before_seq=query.before_seq, limit=query.limit
        )
        rows = [
            {
                "seq": e.seq,
                "at": _iso(e.at),
                "actor": e.actor,
                "action": e.action,
                "object_id": e.object_id,
                "detail": e.detail,
            }
            for e in entries
        ]
        return ToolOutput(_count(rows, "entry", "entries"), {"entries": rows})


def notification_data(item: InboxItem) -> dict[str, Any]:
    """JSON for one notification. ``title`` and ``body`` can hold outside text: show as text."""
    n = item.notification
    return {
        "seq": item.seq,
        "id": n.notification_id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "severity": n.severity,
        "instrument_id": n.instrument_id,
        "ref_id": n.ref_id,
        "is_sample": n.is_sample,
        "created_at": _iso(n.created_at),
        "read_at": None if item.read_at is None else _iso(item.read_at),
    }


def _forecast_data(stored: StoredForecast) -> dict[str, Any]:
    return {
        "seq": stored.seq,
        **stored.forecast.model_dump(mode="json"),
        "recorded_at": _iso(stored.recorded_at),
        "target_day": stored.target_day.isoformat(),
        "late": stored.late,
        "calendar_uncertain": stored.calendar_uncertain,
    }


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _count(items: Any, one: str, many: str = "") -> str:
    n = len(items)
    return f"{n} {one if n == 1 else many or one + 's'}."
