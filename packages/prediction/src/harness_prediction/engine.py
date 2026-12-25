"""Train, test, save and use a model."""

from __future__ import annotations

import hashlib
import json
import logging
import platform
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from importlib import metadata
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from . import rules
from .challengers import challenger_check, compare
from .costs import round_trip_cost
from .data import MarketData, NotEnoughHistory
from .evaluate import (
    MODEL,
    TrainSettings,
    build_report,
    head_factories,
    out_of_sample,
    past_range,
    promotion_checks,
)
from .feature_sets import CORE, builder_of, fingerprint_of
from .features import (
    CONTEXT_COLUMNS,
    FEATURES,
    MIN_HISTORY,
    LookaheadError,
    assert_no_lookahead,
    feature_names,
)
from .labels import build_labels
from .models import ForecastModel, fit_model
from .registry import ModelExistsError, ModelNotFoundError, ModelRegistry
from .tracking import NullTracker, RunTracker
from .types import (
    DEFAULT_SPECS,
    DataKind,
    Forecast,
    ForecastSpec,
    Head,
    ModelCard,
    ModelStatus,
    NoForecast,
    ReleaseCheck,
    utc,
)

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
_LIBRARIES = ("lightgbm", "numpy", "pandas", "scikit-learn")


class ReproductionError(RuntimeError):
    """A model could not be rebuilt exactly from its saved description."""


def _now() -> datetime:
    return datetime.now(UTC)


def library_versions() -> dict[str, str]:
    return {"python": platform.python_version()} | {n: metadata.version(n) for n in _LIBRARIES}


def source_fingerprint() -> str:
    """Changes whenever any file of this package changes."""
    digest = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(f"{path.name}|".encode() + path.read_bytes())
    return digest.hexdigest()


def _stable(value: Any) -> Any:
    """Drop the last float digits, which can differ between machines."""
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return float(f"{value:.9g}") if isinstance(value, float) else value


def release_checks(
    data: MarketData, report: dict[str, object], lookahead: str | None, *, horizon: int
) -> tuple[ReleaseCheck, ...]:
    """All must pass before a model is approved. The limits are strict on purpose."""
    checks: list[ReleaseCheck] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append(ReleaseCheck(name=name, passed=bool(passed), detail=detail))

    def number(*path: str) -> float:
        value: object = report
        for key in path:
            value = value[key]  # type: ignore[index]
        return float("nan") if value is None else float(value)  # type: ignore[arg-type]

    add("real_data", data.kind is DataKind.REAL, f"data kind is {data.kind.value}")
    bias = data.survivorship_warning()
    add("no_survivorship_bias", bias is None, bias or "universe includes stocks that left")
    add("no_lookahead", lookahead is None, lookahead or "features rebuilt from cut data match")
    sessions = number("test_sessions")
    needed = rules.sessions_needed(horizon)
    add(
        "enough_test_data",
        sessions >= needed,
        f"{sessions:.0f} test sessions, need {needed}",
    )
    checks += promotion_checks(report)
    low = number("rank_correlation", "low")
    add("ranks_stocks", low > 0, f"low end of the rank correlation is {low:.4f}, need above 0")
    low = number("portfolio", "net_per_period", "low")
    add("profitable_after_costs", low > 0, f"low end of net return per period is {low:.5f}")
    low = number("portfolio", "pick_excess_over_universe", "low")
    add("picks_beat_universe", low > 0, f"low end of net gain over the universe is {low:.5f}")
    return tuple(checks)


def real_run_checks(spec: ForecastSpec, settings: TrainSettings) -> tuple[ReleaseCheck, ...]:
    """What a run on real prices must also pass: docs/models/pass-rules.md."""
    # Either set of features is allowed. Both runs are listed in the report.
    written = TrainSettings(most_stocks=rules.MOST_STOCKS, features=settings.features)
    differs = [
        name
        for name in TrainSettings.model_fields
        if getattr(settings, name) != getattr(written, name)
    ]
    if spec not in DEFAULT_SPECS:
        differs.append("target or loss")
    return (
        ReleaseCheck(
            name="settings_follow_the_rules",
            passed=not differs,
            detail=f"settings unlike the written ones: {', '.join(sorted(differs)) or 'none'}",
        ),
        ReleaseCheck(
            name="renamed_stocks_joined",
            passed=rules.RENAMES_JOINED,
            detail="renamed stocks are "
            + ("joined" if rules.RENAMES_JOINED else "not joined to their old prices yet"),
        ),
    )


def _build(
    data: MarketData,
    spec: ForecastSpec,
    settings: TrainSettings,
    threads: int,
    now: Callable[[], datetime],
) -> tuple[ModelCard, dict[str, bytes]]:
    """Test by walk-forward, then fit on all known outcomes. Saves nothing."""
    build = builder_of(settings.features)
    frame = build(data)
    if frame.empty:
        raise NotEnoughHistory("no stock has enough history to build features")
    names = feature_names(frame)
    try:
        assert_no_lookahead(data, frame, build=build)
        lookahead = None
    except LookaheadError as error:
        lookahead = str(error).splitlines()[0]
    calendar = data.sessions.to_numpy()
    embargo = max(settings.embargo_sessions, spec.horizon)
    labels = build_labels(data, frame[["instrument_id", "session"]], spec)
    tested = out_of_sample(frame, labels, names, calendar, embargo, settings, threads)
    report = build_report(tested, spec, settings)
    checks = release_checks(data, report, lookahead, horizon=spec.horizon)
    if data.kind is DataKind.REAL:
        checks = (*checks, *real_run_checks(spec, settings))
    if settings.features != CORE:
        core = tuple(name for name in names if name in FEATURES)
        usual = out_of_sample(frame, labels, core, calendar, embargo, settings, threads)
        report["challenge"] = compare(tested, usual, spec, settings)
        checks = (*checks, challenger_check(report["challenge"]))

    known = labels["ret"].notna().to_numpy()
    rows, truth = frame[known], labels[known]
    model = fit_model(
        head_factories(settings, threads)[MODEL],
        rows.loc[:, list(names)],
        truth,
        rows["session"].to_numpy(),
        calendar,
        calibration_blocks=settings.calibration_blocks,
        embargo=embargo,
        method=settings.calibration_method,
    )
    artifacts = model.artifacts()
    code = source_fingerprint()
    fingerprint = data.fingerprint()
    features = fingerprint_of(settings.features)
    identity = {
        "data": fingerprint,
        "features": features,
        "code": code,
        "spec": spec.model_dump(mode="json"),
        "settings": settings.model_dump(mode="json"),
        "libraries": library_versions(),
        "files": {n: hashlib.sha256(b).hexdigest() for n, b in sorted(artifacts.items())},
        "report": _stable(report),
        "checks": [c.model_dump(mode="json") for c in checks],
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    card = ModelCard(
        model_id=f"lgbm-h{spec.horizon}-{digest[:20]}",
        created_at=utc(now()),
        spec=spec,
        status=ModelStatus.APPROVED if all(c.passed for c in checks) else ModelStatus.EXPERIMENTAL,
        data_kind=data.kind,
        data_source=data.source,
        data_fingerprint=fingerprint,
        train_start=rows["session"].min().date(),
        train_end=rows["session"].max().date(),
        label_end=truth["label_end"].max().date(),
        instruments=int(rows["instrument_id"].nunique()),
        rows=len(rows),
        feature_names=names,
        feature_fingerprint=features,
        settings=settings.model_dump(mode="json"),
        library_versions=library_versions(),
        code_version=code,
        checks=checks,
        report=report,
    )
    return card, artifacts


def train(
    data: MarketData,
    spec: ForecastSpec,
    settings: TrainSettings,
    registry: ModelRegistry,
    *,
    tracker: RunTracker | None = None,
    threads: int = 4,
    now: Callable[[], datetime] = _now,
) -> ModelCard:
    """Build a model and save it once.

    The same data, spec, settings, package code and library versions give the same model id.
    """
    card, artifacts = _build(data, spec, settings, threads, now)
    try:
        return registry.card(card.model_id)
    except ModelNotFoundError:
        pass
    try:
        registry.save(card, artifacts)
    except ModelExistsError:
        # Another worker saved the same model first. Only the creation time can differ.
        return registry.card(card.model_id)
    try:
        (tracker or NullTracker()).log(card, artifacts)
    except Exception:
        log.exception("model %s is saved, but the run tracker failed", card.model_id)
    return card


def reproduce(
    data: MarketData, model_id: str, registry: ModelRegistry, *, threads: int = 4
) -> ModelCard:
    """Rebuild a saved model from its description and check that it is the same model."""
    card = registry.card(model_id)
    if data.fingerprint() != card.data_fingerprint:
        raise ReproductionError("this is not the data the model was trained on")
    if library_versions() != card.library_versions:
        raise ReproductionError(f"library versions differ; the model used {card.library_versions}")
    if source_fingerprint() != card.code_version:
        raise ReproductionError("the package code has changed since the model was trained")
    settings = TrainSettings.model_validate(card.settings)
    again, _ = _build(data, card.spec, settings, threads, _now)
    if again.model_id != model_id:
        figures = _differences(_stable(card.report), _stable(again.report))
        differs = f"report ({', '.join(figures[:10])})" if figures else "model"
        raise ReproductionError(f"training again gave a different {differs}, {again.model_id}")
    return card


def _differences(before: Any, after: Any, path: str = "report") -> list[str]:
    """Where two reports differ. Names only, no values."""
    if isinstance(before, dict) and isinstance(after, dict):
        return [
            found
            for key in sorted(before.keys() | after.keys())
            for found in _differences(before.get(key), after.get(key), f"{path}.{key}")
        ]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        pairs = zip(before, after, strict=True)
        return [f for i, (a, b) in enumerate(pairs) for f in _differences(a, b, f"{path}.{i}")]
    return [] if before == after else [path]


def next_weekday(session: date) -> date:
    """Earliest possible next session. Used only when the caller has no exchange calendar."""
    day = session + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


@dataclass(frozen=True)
class Answers:
    """Every member stock of one session is in exactly one of the two."""

    forecasts: list[Forecast]
    refused: list[NoForecast]


def forecast(
    data: MarketData,
    model_id: str,
    registry: ModelRegistry,
    *,
    as_of: date | None = None,
    next_session: date | None = None,
    threads: int = 4,
    now: Callable[[], datetime] = _now,
) -> list[Forecast]:
    """The forecasts of ``answer``, without the stocks that have none."""
    found = answer(
        data,
        model_id,
        registry,
        as_of=as_of,
        next_session=next_session,
        threads=threads,
        now=now,
    )
    return found.forecasts


def answer(
    data: MarketData,
    model_id: str,
    registry: ModelRegistry,
    *,
    as_of: date | None = None,
    next_session: date | None = None,
    threads: int = 4,
    now: Callable[[], datetime] = _now,
) -> Answers:
    """Forecast every member stock on ``as_of`` (default: the newest session), or say why not.

    There is no forecast for a stock that did not trade, has too little history, or has a feature
    far outside anything the model was trained on.

    Data after ``as_of`` is cut off before features are built. The next session comes from
    ``next_session`` or from the data's calendar, so that a holiday does not make a live
    forecast look late.
    """
    card, files = registry.load(model_id)
    if data.kind is not card.data_kind:
        raise ValueError(f"model was trained on {card.data_kind} data, but got {data.kind} data")
    settings = TrainSettings.model_validate(card.settings)
    if fingerprint_of(settings.features) != card.feature_fingerprint:
        raise ReproductionError("the feature code has changed since the model was trained")
    created = utc(now())
    session = as_of or data.sessions[-1].date()
    next_session = next_session or data.next_session(session)
    if created < datetime.combine(session, MARKET_CLOSE, IST):
        raise ValueError(f"session {session} has not closed yet, so its bars are not final")
    if next_session is not None and next_session <= session:
        raise ValueError("next_session must be after as_of")
    known = data.truncated(session)
    fingerprint = known.fingerprint()
    frame = builder_of(settings.features)(known)
    rows = frame[frame["session"] == pd.Timestamp(session)].reset_index(drop=True)
    model = ForecastModel.from_artifacts(files, threads)
    odd = pd.Series(model.seen.unusual(rows), index=rows["instrument_id"], dtype=object)
    refused = [
        NoForecast(
            instrument_id=name,
            as_of_session=session,
            created_at=created,
            spec=card.spec,
            model_id=model_id,
            data_kind=data.kind,
            data_fingerprint=fingerprint,
            reason=reason,
        )
        for name, reason in _refusals(known, odd).items()
    ]
    rows = rows[[not names for names in odd]].reset_index(drop=True)
    if rows.empty:
        return Answers([], refused)
    predicted = model.predict(rows)
    weights = model.top_features(rows)
    tested = card.report["heads"][Head.PROB_POSITIVE.value]["reliability"]
    costs = round_trip_cost(
        rows["instrument_id"],
        rows["session"],
        rows["median_turnover"],
        rows["daily_volatility"],
        settings.costs,
    )
    entry_open = datetime.combine(next_session or next_weekday(session), MARKET_OPEN, IST)
    # Nor is it live if the model or the data already has a later session, for example a special
    # Saturday session before the next weekday.
    later_known = session < card.label_end or session < data.sessions[-1].date()
    backfill = created >= entry_open or later_known
    records: list[dict[str, Any]] = rows[["instrument_id", *CONTEXT_COLUMNS]].to_dict("records")  # type: ignore[assignment]
    forecasts = [
        Forecast(
            forecast_id=Forecast.make_id(model_id, row["instrument_id"], session, card.spec),
            instrument_id=row["instrument_id"],
            as_of_session=session,
            created_at=created,
            is_backfill=backfill,
            spec=card.spec,
            expected_return=float(predicted[Head.EXPECTED_RETURN][i]),
            prob_positive=float(predicted[Head.PROB_POSITIVE][i]),
            prob_target=float(predicted[Head.PROB_TARGET][i]),
            prob_loss=float(predicted[Head.PROB_LOSS][i]),
            round_trip_cost=float(costs[i]),
            reference_close=float(row["close"]),
            median_turnover=float(row["median_turnover"]),
            daily_volatility=float(row["daily_volatility"]),
            regime=str(row["regime"]),
            model_id=model_id,
            model_status=card.status,
            data_kind=data.kind,
            data_fingerprint=fingerprint,
            prob_positive_range=past_range(tested, float(predicted[Head.PROB_POSITIVE][i])),
            top_features=weights[i],
        )
        for i, row in enumerate(records)
    ]
    return Answers(forecasts, refused)


def _refusals(known: MarketData, odd: pd.Series) -> dict[str, str]:
    """Why each stock without a forecast has none. ``odd`` holds the unusual features by stock."""
    today = known.sessions[-1]
    bars = known.bars.groupby("instrument_id")["session"].agg(["count", "max"])
    reasons = {}
    for name in known.members_on(today):
        if name in odd.index:
            if odd[name]:
                reasons[name] = f"unusual input, unlike the training data: {', '.join(odd[name])}"
        elif name not in bars.index or bars.loc[name, "max"] < today:
            reasons[name] = f"no trade on {today.date()}"
        else:
            reasons[name] = (
                f"not enough history: {bars.loc[name, 'count']} of {MIN_HISTORY + 1} sessions"
            )
    return reasons


def summary(card: ModelCard) -> str:
    """A short plain-text result for people."""
    failed: Sequence[ReleaseCheck] = [c for c in card.checks if not c.passed]
    lines = [f"{card.model_id}: {card.status.value}, {card.data_kind.value} data"]
    if card.data_kind is DataKind.SAMPLE:
        lines.append("SAMPLE DATA: these results say nothing about real stocks.")
    lines += [f"  failed {c.name}: {c.detail}" for c in failed]
    return "\n".join(lines)


__all__ = [
    "Answers",
    "ReproductionError",
    "answer",
    "forecast",
    "library_versions",
    "next_weekday",
    "real_run_checks",
    "release_checks",
    "reproduce",
    "summary",
    "train",
]
