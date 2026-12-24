"""Checks price and volume alerts once a day, on closing prices, for an app without live prices.

Any process may run it where the app's ``MonitoringService`` keeps its alerts. It only saves what
fired: that service sends it. Running a day again adds nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import TracebackType
from typing import Self

from .alerts.engine import AlertEngine
from .alerts.gate import QuoteGate
from .alerts.rules import works_on_closes
from .alerts.store import AlertStore, Firing
from .calendar import CalendarError, TradingCalendar
from .clock import Clock
from .db import Database, Storage
from .notify.outbox import Outbox
from .ops.audit import AuditLog
from .ops.metrics import Metrics
from .types import Quote


class DayCheck:
    """The alerts kept in one file or other storage, on the prices of one session. Close it, or use
    it in a ``with``."""

    def __init__(
        self, storage: Path | str | Storage, calendar: TradingCalendar, clock: Clock, day: date
    ) -> None:
        session = calendar.session(day)
        after = calendar.session(calendar.add_sessions(day, 1))
        if session is None or after is None:
            raise CalendarError(f"{day} is not a trading day")
        self._closed_at = session.close
        self._clock = clock
        self._db = Database(storage) if isinstance(storage, Path | str) else storage
        audit = AuditLog(self._db, clock)
        self._store = AlertStore(self._db, clock, audit)
        self._engine = AlertEngine(
            self._store,
            Outbox(self._db, clock),
            audit,
            calendar,
            clock,
            Metrics(),
            # A closing price is news until the next session opens. Then it is an old one.
            gate=QuoteGate(calendar, max_age=after.open - session.close),
        )

    def instruments(self) -> tuple[str, ...]:
        """Those with an alert that a day's close can answer."""
        rules = self._store.list(status="active", limit=None)
        found = (r.spec.instrument_id for r in rules if works_on_closes(r.spec.trigger))
        return tuple(sorted({i for i in found if i is not None}))

    def check(
        self,
        instrument_id: str,
        price: Decimal,
        *,
        source: str,
        volume: int | None = None,
        prev_close: Decimal | None = None,
        volumes: Sequence[int] = (),
        note: str = "",
        is_sample: bool = False,
    ) -> tuple[Firing, ...]:
        """Judge the session's closing ``price``. ``volumes`` are those of the sessions before it,
        oldest first, and ``note`` is added to the message. Raises when it can't be saved: then
        check the day again."""
        quote = Quote(
            instrument_id=instrument_id,
            price=price,
            exchange_ts=self._closed_at,
            received_ts=self._clock.now(),
            source=source,
            day_volume=volume,
            prev_close=prev_close,
            is_sample=is_sample,
        )
        return self._engine.on_day_close(quote, volumes, note).firings

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()
