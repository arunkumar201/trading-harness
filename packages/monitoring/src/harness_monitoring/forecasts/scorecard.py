"""How good the forecasts were, with enough context not to be fooled by the numbers.

The functions are pure and work on (forecast, outcome) pairs. ``ScorecardService`` only loads the
pairs. An undefined number is None, never NaN or a made-up zero.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from statistics import StatisticsError, correlation
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..db import Database
from .ledger import ForecastLedger, StoredForecast
from .models import Decision, Measurement, Outcome, Touch
from .outcomes import outcome_from_row

DEFAULT_MIN_SAMPLE = 30
_Z95 = 1.959963984540054
_BINS = 10
_LOG_CLIP = 1e-6


@dataclass(frozen=True, slots=True)
class Pair:
    stored: StoredForecast
    outcome: Outcome | None
    """The newest revision. None while the forecast waits for its outcome."""


@dataclass(frozen=True, slots=True)
class _Scored:
    stored: StoredForecast
    result: Measurement


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class ScorecardFilter(_Result):
    instrument_id: str | None = None
    model_version: str | None = None
    decision: Decision | None = Decision.ACCEPTED
    """Which forecasts the main numbers cover. None means accepted and rejected together."""
    horizon_sessions: int | None = Field(default=None, ge=1)
    regime: str | None = None
    start: date | None = None
    """First base day, included."""
    end: date | None = None
    """Last base day, included."""
    is_sample: bool = False
    """Sample or real. There is no way to ask for both."""

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.start and self.end and self.end < self.start:
            raise ValueError("end is before start")
        return self


class Interval(_Result):
    low: float
    high: float


class ReliabilityBin(_Result):
    lower: float
    upper: float
    n: int
    mean_probability: float
    event_rate: float


class TouchScore(_Result):
    """How good the chances of touching a target or loss level were."""

    n: int
    mean_probability: float
    event_rate: float
    brier_score: float
    brier_skill: float | None


class ScoreSummary(_Result):
    total: int
    """Always n + unresolved + pending + late."""
    n: int
    """Scored forecasts that the numbers below are based on."""
    unresolved: int
    pending: int
    late: int
    """Saved too late to be fair. Not counted anywhere else."""
    n_target_days: int
    overlapping: bool
    """Some forecasts cover the same sessions, so their results depend on each other."""
    approximate_entries: int
    enough_data: bool
    warnings: tuple[str, ...]
    hit_rate: float | None
    hit_rate_ci95: Interval | None
    """Wilson interval. It assumes independent forecasts, so it is too narrow when they overlap."""
    base_rate: float | None
    """How often the forecast event happened."""
    brier_score: float | None
    brier_skill: float | None
    """1 is perfect; 0 is no better than always saying the base rate of these same forecasts."""
    log_loss: float | None
    calibration_error: float | None
    rank_correlation: float | None
    """Spearman, between the probability and the real return: 1 when a higher chance always went
    with a higher return, 0 when the two are unrelated."""
    reliability: tuple[ReliabilityBin, ...]
    """Bins without a forecast are left out."""
    target: TouchScore | None
    loss: TouchScore | None
    mean_net_return: float | None
    """In the forecast's direction, after costs. Neutral forecasts have none."""
    max_drawdown: float | None
    """Positive fraction. An approximation, see ``max_drawdown``."""
    mean_max_adverse: float | None
    worst_max_adverse: float | None


class Scorecard(_Result):
    filter: ScorecardFilter
    min_sample: int
    overall: ScoreSummary
    by_regime: dict[str, ScoreSummary]
    accepted: ScoreSummary
    """Same filter, accepted forecasts only."""
    rejected: ScoreSummary
    """Same filter, rejected forecasts only. Shows whether the rejections were right."""


def wilson_interval(hits: int, n: int) -> Interval | None:
    """95 percent interval that stays sensible for small samples and rates near 0 or 1."""
    if n == 0:
        return None
    rate, z2 = hits / n, _Z95 * _Z95
    centre = (rate + z2 / (2 * n)) / (1 + z2 / n)
    half = _Z95 * math.sqrt(rate * (1 - rate) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return Interval(low=max(0.0, centre - half), high=min(1.0, centre + half))


def brier_score(probabilities: Sequence[float], events: Sequence[bool]) -> float | None:
    return _mean([(p - e) ** 2 for p, e in zip(probabilities, events, strict=True)])


def brier_skill(probabilities: Sequence[float], events: Sequence[bool]) -> float | None:
    """None when the event always or never happened: there is nothing to be better than."""
    score, rate = brier_score(probabilities, events), _mean(events)
    if score is None or rate is None or rate in (0.0, 1.0):
        return None
    return 1 - score / (rate * (1 - rate))


def log_loss(probabilities: Sequence[float], events: Sequence[bool]) -> float | None:
    """Clipped, so one wrong forecast at 0 or 1 is costly but not infinite."""
    losses = []
    for p, event in zip(probabilities, events, strict=True):
        clipped = min(max(p, _LOG_CLIP), 1 - _LOG_CLIP)
        losses.append(-math.log(clipped if event else 1 - clipped))
    return _mean(losses)


def reliability_bins(
    probabilities: Sequence[float], events: Sequence[bool]
) -> tuple[ReliabilityBin, ...]:
    """Ten equal-width bins. A probability of exactly 1 goes into the last one."""
    groups: defaultdict[int, list[tuple[float, bool]]] = defaultdict(list)
    for p, event in zip(probabilities, events, strict=True):
        groups[min(int(p * _BINS), _BINS - 1)].append((p, event))
    return tuple(
        ReliabilityBin(
            lower=index / _BINS,
            upper=(index + 1) / _BINS,
            n=len(group),
            mean_probability=sum(p for p, _ in group) / len(group),
            event_rate=sum(e for _, e in group) / len(group),
        )
        for index, group in sorted(groups.items())
    )


def calibration_error(bins: Sequence[ReliabilityBin]) -> float | None:
    """Expected calibration error: the average gap between said and seen, weighted by count."""
    n = sum(b.n for b in bins)
    if n == 0:
        return None
    return sum(b.n * abs(b.mean_probability - b.event_rate) for b in bins) / n


def rank_correlation(probabilities: Sequence[float], returns: Sequence[float]) -> float | None:
    """None for fewer than two forecasts, or when all chances or all returns are the same."""
    try:
        return correlation(probabilities, returns, method="ranked")
    except StatisticsError:
        return None


def max_drawdown(trades: Iterable[tuple[date, int, float]]) -> float | None:
    """Largest fall from a peak, from (target day, horizon, net return) triples.

    An approximation. It models an equal-weight ladder: with a horizon of h sessions, 1/h of the
    money goes into each day's forecasts, so overlapping forecasts don't count the same money
    twice. Each target day adds the mean of (net return / h). Losses inside a holding period don't
    show, so the real drawdown can be deeper.
    """
    by_day: defaultdict[date, list[float]] = defaultdict(list)
    for day, horizon, net in trades:
        by_day[day].append(net / horizon)
    if not by_day:
        return None
    equity = peak = 1.0
    worst = 0.0
    for day in sorted(by_day):
        step = sum(by_day[day]) / len(by_day[day])
        equity *= max(0.0, 1 + step)
        peak = max(peak, equity)
        worst = max(worst, 1 - equity / peak)
    return worst


def summarise(pairs: Sequence[Pair], *, min_sample: int = DEFAULT_MIN_SAMPLE) -> ScoreSummary:
    """Score one group of forecasts. Refuses a mix of sample and real ones."""
    if len({p.stored.forecast.is_sample for p in pairs}) > 1:
        raise ValueError("sample and real forecasts can't be scored together")
    on_time = [p for p in pairs if not p.stored.late]
    scored = [
        _Scored(p.stored, p.outcome.measurement)
        for p in on_time
        if p.outcome is not None and p.outcome.measurement is not None
    ]
    pending = sum(p.outcome is None for p in on_time)
    n = len(scored)
    unresolved = len(on_time) - n - pending
    hits = sum(s.result.hit for s in scored)
    probabilities = [s.stored.forecast.probability for s in scored]
    events = [s.result.event_happened for s in scored]
    bins = reliability_bins(probabilities, events)
    nets = [
        (s.stored.target_day, s.stored.forecast.horizon_sessions, s.result.net_return)
        for s in scored
        if s.result.net_return is not None
    ]
    adverse = [s.result.max_adverse for s in scored if s.result.max_adverse is not None]
    n_days = len({s.stored.target_day for s in scored})
    overlapping = _overlap(scored)
    approximate = sum(s.result.entry_basis.approximate for s in scored)
    return ScoreSummary(
        total=len(pairs),
        n=n,
        unresolved=unresolved,
        pending=pending,
        late=len(pairs) - len(on_time),
        n_target_days=n_days,
        overlapping=overlapping,
        approximate_entries=approximate,
        enough_data=n >= min_sample,
        warnings=_warnings(n, n_days, unresolved, overlapping, approximate, min_sample),
        hit_rate=hits / n if n else None,
        hit_rate_ci95=wilson_interval(hits, n),
        base_rate=_mean(events),
        brier_score=brier_score(probabilities, events),
        brier_skill=brier_skill(probabilities, events),
        log_loss=log_loss(probabilities, events),
        calibration_error=calibration_error(bins),
        rank_correlation=rank_correlation(probabilities, [s.result.actual_return for s in scored]),
        reliability=bins,
        target=_touch_score([(s.stored.forecast.target, s.result.target_touched) for s in scored]),
        loss=_touch_score([(s.stored.forecast.loss, s.result.loss_touched) for s in scored]),
        mean_net_return=_mean([net for _, _, net in nets]),
        max_drawdown=max_drawdown(nets),
        mean_max_adverse=_mean(adverse),
        worst_max_adverse=min(adverse, default=None),
    )


def _touch_score(rows: Sequence[tuple[Touch | None, bool | None]]) -> TouchScore | None:
    known = [(t.probability, hit) for t, hit in rows if t is not None and hit is not None]
    if not known:
        return None
    probabilities, events = [p for p, _ in known], [hit for _, hit in known]
    return TouchScore(
        n=len(known),
        mean_probability=sum(probabilities) / len(known),
        event_rate=sum(events) / len(known),
        brier_score=brier_score(probabilities, events) or 0.0,
        brier_skill=brier_skill(probabilities, events),
    )


def build_scorecard(
    pairs: Sequence[Pair], filters: ScorecardFilter, *, min_sample: int = DEFAULT_MIN_SAMPLE
) -> Scorecard:
    matching = [p for p in pairs if _matches(p.stored, filters)]

    def score(keep: Callable[[Pair], bool]) -> ScoreSummary:
        return summarise([p for p in matching if keep(p)], min_sample=min_sample)

    chosen = [p for p in matching if filters.decision in (None, p.stored.forecast.decision)]
    regimes: defaultdict[str, list[Pair]] = defaultdict(list)
    for pair in chosen:
        regimes[pair.stored.forecast.regime].append(pair)
    return Scorecard(
        filter=filters,
        min_sample=min_sample,
        overall=summarise(chosen, min_sample=min_sample),
        by_regime={
            name: summarise(group, min_sample=min_sample) for name, group in sorted(regimes.items())
        },
        accepted=score(lambda p: p.stored.forecast.decision is Decision.ACCEPTED),
        rejected=score(lambda p: p.stored.forecast.decision is Decision.REJECTED),
    )


class ScorecardService:
    def __init__(
        self, db: Database, ledger: ForecastLedger, *, min_sample: int = DEFAULT_MIN_SAMPLE
    ) -> None:
        self._db = db
        self._ledger = ledger
        self._min_sample = min_sample

    def score(self, filters: ScorecardFilter | None = None) -> Scorecard:
        filters = filters or ScorecardFilter()
        return build_scorecard(self.pairs(filters), filters, min_sample=self._min_sample)

    def pairs(self, filters: ScorecardFilter) -> list[Pair]:
        """Forecasts with their newest result, oldest first.

        Narrowed only by the columns the database has. ``build_scorecard`` applies the full filter.
        """
        rows = self._db.all(
            "SELECT f.*, o.revision, o.status, o.evaluated_us, o.payload AS outcome_payload"
            " FROM forecasts f LEFT JOIN forecast_outcomes o ON o.forecast_id=f.forecast_id"
            " AND o.revision=(SELECT MAX(l.revision) FROM forecast_outcomes l"
            " WHERE l.forecast_id=f.forecast_id)"
            " WHERE f.is_sample=?1 AND (?2 IS NULL OR f.instrument_id=?2)"
            " AND (?3 IS NULL OR f.model_version=?3) ORDER BY f.seq",
            (int(filters.is_sample), filters.instrument_id, filters.model_version),
        )
        return [
            Pair(
                self._ledger.from_row(row),
                None if row["revision"] is None else outcome_from_row(row),
            )
            for row in rows
        ]


def _matches(stored: StoredForecast, filters: ScorecardFilter) -> bool:
    """Everything but the decision, which the accepted/rejected comparison needs unfiltered."""
    f = stored.forecast
    return (
        f.is_sample == filters.is_sample
        and filters.instrument_id in (None, f.instrument_id)
        and filters.model_version in (None, f.model_version)
        and filters.horizon_sessions in (None, f.horizon_sessions)
        and filters.regime in (None, f.regime)
        and (filters.start is None or f.base_day >= filters.start)
        and (filters.end is None or f.base_day <= filters.end)
    )


def _overlap(scored: Sequence[_Scored]) -> bool:
    """Whether two forecasts share a session. Other instruments count: a market moves together."""
    windows = sorted((s.stored.forecast.base_day, s.stored.target_day) for s in scored)
    latest_end = date.min
    for start, end in windows:
        if start < latest_end:
            return True
        latest_end = max(latest_end, end)
    return False


def _warnings(
    n: int, n_days: int, unresolved: int, overlapping: bool, approximate: int, min_sample: int
) -> tuple[str, ...]:
    found = []
    if unresolved:
        found.append(
            f"{unresolved} forecasts have no result and are left out. If they are the ones that"
            " fell, these numbers look better than they were."
        )
    if n < min_sample:
        found.append(f"Only {n} scored forecasts; at least {min_sample} are needed.")
    elif n_days < min_sample:
        found.append(f"The {n} forecasts end on only {n_days} different days.")
    if overlapping:
        found.append(
            "Forecasts overlap in time, so they are not independent and the interval is too narrow."
        )
    if approximate:
        found.append(f"{approximate} forecasts use an approximate entry price.")
    return tuple(found)


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None
