"""The forecast record: append-only, hash chained, and written before the outcome is known.

A track record is worth something only if nobody can add a forecast after seeing the result, or
drop a bad one. So the ledger refuses a forecast once its target session has closed, flags one
that was saved suspiciously late, and lets the database refuse any later change.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from ..calendar import CalendarError, TradingCalendar
from ..chain import GENESIS, chain_hash
from ..clock import Clock, from_us, to_us
from ..db import NO_LIMIT, Row, Storage
from ..ops.audit import AuditLog
from ..ops.metrics import Metrics
from .models import Decision, ForecastRecord

_ONE_DAY = timedelta(days=1)
_HASHED_COLUMNS = (
    "forecast_id",
    "instrument_id",
    "model_version",
    "decision",
    "made_us",
    "recorded_us",
    "base_day",
    "target_day",
    "late",
    "is_sample",
    "payload",
)


class ForecastRejectedError(ValueError):
    """The forecast can't be saved as an honest one. The message says why."""


class ForecastConflictError(ValueError):
    """The id is already used by a forecast with different content."""


class UnknownForecastError(LookupError):
    """No forecast has this id."""


@dataclass(frozen=True, slots=True)
class StoredForecast:
    seq: int
    forecast: ForecastRecord
    recorded_at: datetime
    target_day: date
    target_close: datetime | None
    """None when the calendar now says that the target day has no session."""
    late: bool
    """Part of the outcome could already be seen when it was saved. Not in the headline scores."""
    calendar_uncertain: bool
    """The holiday list isn't known to be complete, so the target day may be wrong."""
    hash: str

    def is_over(self, at: datetime, calendar: TradingCalendar) -> bool:
        """True after the target session's close."""
        if self.target_close is None:
            return calendar.local_date(at) > self.target_day
        return at > self.target_close


class ForecastLedger:
    """``audit`` must use the same ``Storage`` object, so both rows commit together."""

    def __init__(
        self,
        db: Storage,
        calendar: TradingCalendar,
        clock: Clock,
        audit: AuditLog,
        metrics: Metrics,
        *,
        late_after: timedelta = timedelta(minutes=5),
        max_clock_skew: timedelta = timedelta(seconds=30),
    ) -> None:
        self._db = db
        self._calendar = calendar
        self._clock = clock
        self._audit = audit
        self._metrics = metrics
        self._late_after = late_after
        self._max_skew = max_clock_skew

    def record(self, forecast: ForecastRecord, actor: str) -> StoredForecast:
        """Save a forecast. Saving the same one again returns the first copy, at any time."""
        payload = forecast.canonical_payload()
        with self._db.transaction(durable=True):
            existing = self._row(forecast.forecast_id)
            if existing is not None:
                if existing["payload"] != payload:
                    raise ForecastConflictError(
                        f"forecast {forecast.forecast_id} already exists with different content"
                    )
                return self.from_row(existing)
            # Read the clock while holding the write lock: waiting for it may pass the close.
            now = self._clock.now()
            target_day = self._check(forecast, now)
            late = self._is_late(forecast, now)
            row: dict[str, Any] = {
                "forecast_id": forecast.forecast_id,
                "instrument_id": forecast.instrument_id,
                "model_version": forecast.model_version,
                "decision": forecast.decision.value,
                "made_us": to_us(forecast.made_at),
                "recorded_us": to_us(now),
                "base_day": forecast.base_day.isoformat(),
                "target_day": target_day.isoformat(),
                "late": int(late),
                "is_sample": int(forecast.is_sample),
                "payload": payload,
            }
            last = self._db.one("SELECT hash FROM forecasts ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            digest = chain_hash(prev, row)
            self._db.execute(
                "INSERT INTO forecasts(forecast_id,instrument_id,model_version,decision,made_us,"
                "recorded_us,base_day,target_day,late,is_sample,payload,prev_hash,hash)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*(row[name] for name in _HASHED_COLUMNS), prev, digest),
            )
            self._audit.record(
                actor,
                "forecast.recorded",
                forecast.forecast_id,
                {"decision": row["decision"], "late": late, "hash": digest},
            )
            saved = self.require(forecast.forecast_id)
        self._metrics.forecasts.labels(forecast.decision.value).inc()
        return saved

    def _check(self, forecast: ForecastRecord, now: datetime) -> date:
        """Return the target day, or refuse."""
        if forecast.made_at > now + self._max_skew:
            raise ForecastRejectedError("made_at is in the future")
        base = self._calendar.session(forecast.base_day)
        if base is None:
            raise ForecastRejectedError(f"{forecast.base_day} is not a trading session")
        if forecast.made_at < base.open:
            raise ForecastRejectedError("made_at is before the base session opened")
        try:
            target_day = self._calendar.add_sessions(forecast.base_day, forecast.horizon_sessions)
        except CalendarError as error:
            raise ForecastRejectedError(f"no target day: {error}") from error
        target = self._calendar.session(target_day)
        if target is None or now >= target.close:
            raise ForecastRejectedError(
                f"the target session {target_day} has closed, so the outcome is already known"
            )
        return target_day

    def _is_late(self, forecast: ForecastRecord, now: datetime) -> bool:
        """Saved long after it was made, or once the next session, whose move it claims to
        predict, had opened. There is no grace there: the opening price is already known."""
        if now - forecast.made_at > self._late_after:
            return True
        following = self._calendar.session(self._calendar.add_sessions(forecast.base_day, 1))
        return following is not None and now >= following.open

    def get(self, forecast_id: str) -> StoredForecast | None:
        row = self._row(forecast_id)
        return None if row is None else self.from_row(row)

    def require(self, forecast_id: str) -> StoredForecast:
        """Like ``get``, but an unknown id is an error."""
        found = self.get(forecast_id)
        if found is None:
            raise UnknownForecastError(f"no forecast {forecast_id}")
        return found

    def list(
        self,
        *,
        instrument_id: str | None = None,
        decision: Decision | None = None,
        model_version: str | None = None,
        is_open: bool | None = None,
        is_sample: bool | None = None,
        before_seq: int | None = None,
        limit: int | None = 100,
    ) -> tuple[StoredForecast, ...]:
        """Newest first. Open means that the target session hasn't closed. No limit when None."""
        rows = self._db.all(
            "SELECT * FROM forecasts WHERE (instrument_id=?1 OR ?1 IS NULL)"
            " AND (decision=?2 OR ?2 IS NULL) AND (model_version=?3 OR ?3 IS NULL)"
            " AND ((CASE WHEN target_day>?5 THEN 1 ELSE 0 END)=?4 OR ?4 IS NULL)"
            " AND (is_sample=?6 OR ?6 IS NULL)"
            " AND (seq<?7 OR ?7 IS NULL) ORDER BY seq DESC LIMIT ?8",
            (
                instrument_id,
                decision.value if decision else None,
                model_version,
                None if is_open is None else int(is_open),
                self._last_closed_day().isoformat(),
                None if is_sample is None else int(is_sample),
                before_seq,
                NO_LIMIT if limit is None else limit,
            ),
        )
        return tuple(self.from_row(row) for row in rows)

    def _last_closed_day(self) -> date:
        now = self._clock.now()
        today = self._calendar.local_date(now)
        try:
            session = self._calendar.session(today)
        except CalendarError:  # No holiday list: count today as open, and keep the app running.
            return today - _ONE_DAY
        if session is not None and now < session.close:
            return today - _ONE_DAY
        return today

    def first_broken_seq(self) -> int | None:
        """Check the whole chain. None means that it is intact."""
        prev = GENESIS
        for row in self._db.all("SELECT * FROM forecasts ORDER BY seq"):
            content = {name: row[name] for name in _HASHED_COLUMNS}
            if row["prev_hash"] != prev or row["hash"] != chain_hash(prev, content):
                return int(row["seq"])
            prev = row["hash"]
        return None

    def from_row(self, row: Row) -> StoredForecast:
        """Build a forecast from a row of the ``forecasts`` table."""
        forecast = ForecastRecord.model_validate_json(row["payload"])
        target_day = date.fromisoformat(row["target_day"])
        target = self._calendar.session(target_day)
        return StoredForecast(
            seq=row["seq"],
            forecast=forecast,
            recorded_at=from_us(row["recorded_us"]),
            target_day=target_day,
            target_close=None if target is None else target.close,
            late=bool(row["late"]),
            calendar_uncertain=not (
                self._calendar.covers(forecast.base_day) and self._calendar.covers(target_day)
            ),
            hash=row["hash"],
        )

    def _row(self, forecast_id: str) -> Row | None:
        return self._db.one("SELECT * FROM forecasts WHERE forecast_id=?", (forecast_id,))
