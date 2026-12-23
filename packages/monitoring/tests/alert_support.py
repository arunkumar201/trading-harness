from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from conftest import ist
from harness_monitoring.alerts.engine import AlertEngine
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.alerts.store import AlertStore, Firing
from harness_monitoring.calendar import TradingCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.outbox import Outbox
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.ops.metrics import Metrics
from harness_monitoring.types import MarketEvent, Quote

DAY = date(2026, 12, 22)
STOCK = "NSE:RELIANCE"


class Desk:
    """One engine on one file. ``restart`` is a new process on the same file."""

    def __init__(self, path: Path, calendar: TradingCalendar, clock: ManualClock) -> None:
        self.path, self.calendar, self.clock = path, calendar, clock
        self._open()

    def _open(self) -> None:
        self.db = Database(self.path)
        self.audit = AuditLog(self.db, self.clock)
        self.store = AlertStore(self.db, self.clock, self.audit)
        self.metrics = Metrics()
        self.engine = AlertEngine(
            self.store,
            Outbox(self.db, self.clock),
            self.audit,
            self.calendar,
            self.clock,
            self.metrics,
        )

    def restart(self) -> None:
        self.db.close()
        self._open()

    def twin(self) -> Desk:
        return Desk(self.path, self.calendar, self.clock)

    def add(self, trigger: dict[str, Any], **fields: Any) -> str:
        if trigger["kind"] not in ("event", "daily_loss"):
            fields.setdefault("instrument_id", STOCK)
        spec = AlertSpec.model_validate({"name": "test", "trigger": trigger, **fields})
        rule = self.store.create(spec, "arun")
        self.engine.refresh()
        return rule.rule_id

    def quote(self, price: Any, at: datetime | None = None, **fields: Any) -> Quote:
        at = at or self.clock.now()
        values: dict[str, Any] = {"instrument_id": STOCK, "source": "test", **fields}
        values.setdefault("received_ts", at)
        return Quote(price=Decimal(str(price)), exchange_ts=at, **values)

    def send(self, price: Any, *, after: float = 1, **fields: Any) -> tuple[Firing, ...]:
        """A fresh quote, ``after`` seconds after the last one."""
        self.clock.advance(timedelta(seconds=after))
        result = self.engine.on_quote(self.quote(price, **fields))
        assert result.gate == "accepted", result
        return result.firings

    def fired(self, prices: Iterable[Any], **fields: Any) -> list[int]:
        """Which of these prices fired, by position."""
        return [i for i, price in enumerate(prices) if self.send(price, **fields)]

    def saved(self) -> tuple[Firing, ...]:
        return self.store.firings(limit=10_000)


def event(clock: ManualClock, event_id: str = "n1", **fields: Any) -> MarketEvent:
    now = clock.now()
    values: dict[str, Any] = {
        "kind": "news",
        "headline": "Refinery fire at Reliance plant",
        "source": "wire",
        "occurred_at": now,
        "received_at": now,
        "instruments": (STOCK,),
        **fields,
    }
    return MarketEvent(event_id=event_id, **values)


def next_open(day: date) -> datetime:
    return ist(day, 9, 15)
