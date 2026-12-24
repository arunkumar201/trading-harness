"""Shared record types. Everything that leaves this package is one of these.

Return and probability fields are fractions (0.05 means 5%). Times are timezone-aware UTC.
Sessions are exchange trading dates in Asia/Kolkata.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = 1


class Record(BaseModel):
    """Immutable base: unknown fields are errors, so schema drift is caught early. No NaN."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", protected_namespaces=(), allow_inf_nan=False
    )


class DataKind(StrEnum):
    """Where the prices came from. SAMPLE is made-up data and proves nothing about a model."""

    REAL = "real"
    SAMPLE = "sample"


class ModelStatus(StrEnum):
    """APPROVED only if every release check passed on real data."""

    APPROVED = "approved"
    EXPERIMENTAL = "experimental"


class Head(StrEnum):
    """The four separate predictions. They are never mixed into one number."""

    EXPECTED_RETURN = "expected_return"
    PROB_POSITIVE = "prob_positive"
    PROB_TARGET = "prob_target"
    PROB_LOSS = "prob_loss"


PROBABILITY_HEADS: tuple[Head, ...] = (Head.PROB_POSITIVE, Head.PROB_TARGET, Head.PROB_LOSS)


class ForecastSpec(Record):
    """What exactly is being forecast.

    A forecast is made after the close of session ``t``. Entry is the open of session ``t+1``.
    Exit is the close of session ``t+horizon``. Target and loss are touches of the daily high and
    low between entry and exit; both can happen in the same window.
    """

    horizon: int = Field(ge=1, le=250, description="Trading sessions from forecast to exit")
    target: float = Field(gt=0, lt=5, description="Gain that counts as a target hit")
    loss: float = Field(gt=0, lt=1, description="Fall that counts as a loss hit (positive number)")

    @property
    def key(self) -> str:
        return f"h{self.horizon}_t{self.target:g}_l{self.loss:g}"


DEFAULT_SPECS: tuple[ForecastSpec, ...] = (
    ForecastSpec(horizon=1, target=0.02, loss=0.02),
    ForecastSpec(horizon=5, target=0.03, loss=0.03),
    ForecastSpec(horizon=10, target=0.05, loss=0.05),
    ForecastSpec(horizon=20, target=0.08, loss=0.06),
)


class FeatureWeight(Record):
    """How far one feature moved the chance of a gain for one stock."""

    name: str
    weight: float = Field(description="Change in log-odds before calibration; above 0 is up")


class Forecast(Record):
    """One saved forecast for one stock and one horizon. Written once, never edited."""

    schema_version: int = SCHEMA_VERSION
    forecast_id: str = Field(description="Same model, stock, session and spec give the same id")
    instrument_id: str = Field(description="EXCHANGE:SYMBOL, for example NSE:RELIANCE")
    as_of_session: date = Field(description="Last session whose data was used")
    created_at: AwareDatetime
    is_backfill: bool = Field(
        description="True if made after the entry session opened. Never count it as a live forecast"
    )
    spec: ForecastSpec
    expected_return: float = Field(description="Entry open to exit close, before costs")
    prob_positive: float = Field(ge=0, le=1, description="P(return > 0), before costs")
    prob_target: float = Field(ge=0, le=1, description="P(high touches entry * (1 + target))")
    prob_loss: float = Field(ge=0, le=1, description="P(low touches entry * (1 - loss))")
    round_trip_cost: float = Field(ge=0, description="Estimated charges and slippage, both sides")
    reference_close: float = Field(gt=0, description="Close on as_of_session")
    median_turnover: float = Field(ge=0, description="20-session median traded value, INR")
    daily_volatility: float = Field(ge=0, description="20-session standard deviation of returns")
    regime: str
    model_id: str
    model_status: ModelStatus
    data_kind: DataKind
    data_fingerprint: str = Field(description="Hash of the exact bars used to make this forecast")
    prob_positive_range: tuple[float, float] | None = Field(
        default=None,
        description="How often a gain followed when the model's tests gave about this chance, with "
        "90% confidence, widened to hold prob_positive. None when there were too few tests",
    )
    top_features: tuple[FeatureWeight, ...] = Field(
        default=(), description="The features that weighed most in prob_positive, largest first"
    )

    @property
    def net_expected_return(self) -> float:
        return self.expected_return - self.round_trip_cost

    @staticmethod
    def make_id(model_id: str, instrument_id: str, as_of: date, spec: ForecastSpec) -> str:
        raw = f"{model_id}|{instrument_id}|{as_of.isoformat()}|{spec.key}"
        return "fc_" + hashlib.sha256(raw.encode()).hexdigest()[:24]


class NoForecast(Record):
    """The model gives no forecast for this stock, and why."""

    instrument_id: str
    as_of_session: date
    created_at: AwareDatetime
    spec: ForecastSpec
    model_id: str
    data_kind: DataKind
    data_fingerprint: str = Field(description="Hash of the exact bars that were looked at")
    reason: str = Field(description="Safe to show to a user")

    @property
    def forecast_id(self) -> str:
        """The id that the forecast would have had."""
        return Forecast.make_id(self.model_id, self.instrument_id, self.as_of_session, self.spec)


class ReleaseCheck(Record):
    """One pass or fail condition for approving a model."""

    name: str
    passed: bool
    detail: str


class ModelCard(Record):
    """Everything needed to know, trust or repeat a model."""

    schema_version: int = SCHEMA_VERSION
    model_id: str
    created_at: AwareDatetime
    spec: ForecastSpec
    status: ModelStatus
    data_kind: DataKind
    data_source: str
    data_fingerprint: str
    train_start: date
    train_end: date = Field(description="Last session used as a training or calibration input")
    label_end: date = Field(description="Last session that any training label looked at")
    instruments: int
    rows: int
    feature_names: tuple[str, ...]
    feature_fingerprint: str
    settings: dict[str, Any]
    library_versions: dict[str, str]
    code_version: str
    checks: tuple[ReleaseCheck, ...]
    report: dict[str, Any] = Field(description="Walk-forward results as plain JSON")

    @model_validator(mode="after")
    def _approval_is_earned(self) -> Self:
        if self.status is ModelStatus.APPROVED:
            if self.data_kind is not DataKind.REAL:
                raise ValueError("a model tested on sample data can never be approved")
            if not self.checks or not all(c.passed for c in self.checks):
                raise ValueError("approved needs every release check to pass")
        return self


class RankingPolicy(Record):
    """Limits a stock must pass. No stock passing is a normal, valid answer."""

    max_names: int = Field(default=10, ge=1, le=200)
    min_net_return: float = Field(default=0.005, ge=0)
    bullish_min_prob: float = Field(default=0.55, ge=0.5, le=1)
    bearish_max_prob: float = Field(default=0.45, ge=0, le=0.5)
    bullish_max_prob_loss: float = Field(default=0.5, ge=0, le=1)
    min_median_turnover: float = Field(default=2e7, ge=0, description="INR; default is 2 crore")
    allow_experimental: bool = False


class RankedStock(Record):
    rank: int = Field(ge=1)
    score: float = Field(description="Net expected return per unit of horizon volatility")
    forecast: Forecast


class Ranking(Record):
    """Bullish and bearish lists for one session and horizon. Either list may be empty."""

    as_of_session: date | None
    spec: ForecastSpec
    bullish: tuple[RankedStock, ...]
    bearish: tuple[RankedStock, ...]
    considered: int
    rejected: dict[str, int] = Field(description="How many stocks each limit removed")
    note: str
    data_kind: DataKind | None
    model_status: ModelStatus | None


def utc(value: datetime) -> datetime:
    """Reject naive datetimes and convert the rest to UTC."""
    from datetime import UTC

    if value.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(UTC)
