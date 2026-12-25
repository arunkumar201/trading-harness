"""Reads the saved forecasts for the API and the chat, each with its model and track record.

It only reads. ``harness_api.forecasts`` writes them, and the worker calls that every evening. A
real price source shows forecasts from real prices only, and the sample one only sample forecasts.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import orjson
from harness.market import MarketDataProvider, UnknownSymbol, listings
from sqlalchemy import ColumnElement, and_, func, select

from harness_api.db import ForecastRow, JobRow, ModelRow, Sessions
from harness_api.schemas import (
    ForecastHistory,
    ForecastModel,
    ForecastRankings,
    ForecastView,
    NoForecastView,
    RankedForecast,
    StockForecasts,
    TrackRecord,
)
from harness_api.track_record import Saved, prediction, results, summarise, was_right

_EXCHANGE = "NSE:"
_TRUST = {"active": 3, "shadow": 2, "candidate": 1, "retired": 0}
"""Whose forecast is shown when several models have one."""


@dataclass(frozen=True, slots=True)
class _Scored:
    key: tuple[date, int]  # the newest session, and how many forecasts there were
    record: TrackRecord
    returns: dict[str, float]


def is_in_use(row: ForecastRow) -> bool:
    """Whether it came in time, from a model that was in use then.

    With real prices only a model in use counts. Sample prices only have models on trial.
    """
    stages = {"active", "shadow"} if row.is_sample else {"active"}
    return not row.late and row.stage in stages


def is_watched(row: ForecastRow) -> bool:
    """Whether the app follows this forecast. Not one that a limit kept out."""
    return row.decision == "accepted" and is_in_use(row)


class ForecastReader:
    def __init__(self, sessions: Sessions, provider: MarketDataProvider) -> None:
        self._sessions = sessions
        self._provider = provider
        self._scored: dict[str, _Scored] = {}
        self._scoring = asyncio.Lock()

    @property
    def synthetic(self) -> bool:
        return self._provider.synthetic

    async def stock(self, symbol: str, horizon: int | None = None) -> StockForecasts:
        """For each horizon the newest answer of the most trusted model."""
        name = _plain(symbol)
        newest = self._of(name, horizon).with_only_columns(func.max(ForecastRow.seq))
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ForecastRow).where(
                    ForecastRow.seq.in_(newest.group_by(ForecastRow.model_version))
                )
            )
            found = [(row, orjson.loads(row.payload)) for row in rows]
        if not found:
            await self._check(name)
        models = await self._models({row.model_version for row, _ in found})
        best: dict[int, tuple[ForecastRow, dict[str, Any]]] = {}
        for row, said in found:
            ahead = said["spec"]["horizon"]
            if ahead not in best or self._before(best[ahead][0], row, models):
                best[ahead] = (row, said)
        chosen = [best[ahead] for ahead in sorted(best)]
        forecasts, without = [], []
        for row, said in chosen:
            if row.decision == "none":
                without.append(
                    NoForecastView(
                        model_id=row.model_version,
                        horizon=said["spec"]["horizon"],
                        as_of=row.base_day,
                        made_at=row.made_at,
                        reason=row.reason or "",
                    )
                )
            else:
                forecasts.append(await self._view(row, said, models))
        used = {row.model_version for row, _ in chosen}
        return StockForecasts(
            symbol=name,
            forecasts=forecasts,
            without=without,
            models=[await self._model(models[name]) for name in sorted(used)],
            synthetic=self._provider.synthetic,
        )

    async def history(self, symbol: str, horizon: int, limit: int) -> ForecastHistory:
        name = _plain(symbol)
        async with self._sessions() as session:
            rows = await session.scalars(
                self._of(name, horizon)
                .where(ForecastRow.decision != "none")
                .order_by(ForecastRow.seq.desc())
                .limit(limit)
            )
            found = [(row, orjson.loads(row.payload)) for row in rows]
        if not found:
            await self._check(name)
        models = await self._models({row.model_version for row, _ in found})
        return ForecastHistory(
            symbol=name,
            horizon=horizon,
            forecasts=[await self._view(row, said, models) for row, said in found],
            models=[await self._model(models[name]) for name in sorted(models)],
            synthetic=self._provider.synthetic,
        )

    async def rankings(
        self, horizon: int, *, allow_experimental: bool = False, most: int = 10
    ) -> ForecastRankings:
        """The newest session of the most trusted model. Only an active model is ranked unasked."""
        async with self._sessions() as session:
            days = (
                await session.execute(
                    select(ForecastRow.model_version, func.max(ForecastRow.base_day))
                    .where(ForecastRow.horizon == horizon, self._readable())
                    .group_by(ForecastRow.model_version)
                )
            ).all()
        models = await self._models({name for name, _ in days})
        if not days:
            return ForecastRankings(
                horizon=horizon,
                as_of=None,
                model=None,
                held_back=False,
                bearish_tested=False,
                bullish=[],
                bearish=[],
                nearest=[],
                considered=0,
                left_out={},
                without_forecast=0,
                synthetic=self._provider.synthetic,
            )
        model_id, day = max(days, key=lambda d: (_TRUST[models[d[0]].stage], d[1], d[0]))
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(ForecastRow).where(
                        ForecastRow.model_version == model_id, ForecastRow.base_day == day
                    )
                )
            ).all()
        model = models[model_id]
        held_back = model.stage != "active" and not allow_experimental
        tested = bool(model.scores.get("bearish_tested"))
        bullish: list[RankedForecast] = []
        bearish: list[RankedForecast] = []
        passed = {row.id: row for row in rows if row.decision == "accepted"}
        if passed and not held_back:
            ranked = await asyncio.to_thread(_rank, [row.payload for row in passed.values()], most)
            for side, stocks in ((bullish, ranked.bullish), (bearish, ranked.bearish)):
                if side is bearish and not (tested or allow_experimental):
                    continue
                for stock in stocks:
                    row = passed[stock.forecast.forecast_id]
                    view = await self._view(row, orjson.loads(row.payload), models)
                    side.append(RankedForecast(rank=stock.rank, score=stock.score, forecast=view))
        nearest: list[ForecastView] = []
        if not held_back:
            removed = [
                (row, orjson.loads(row.payload)) for row in rows if row.decision == "rejected"
            ]
            removed.sort(
                key=lambda one: one[1]["expected_return"] - one[1]["round_trip_cost"], reverse=True
            )
            nearest = [await self._view(row, said, models) for row, said in removed[:most]]
        without = sum(row.decision == "none" for row in rows)
        return ForecastRankings(
            horizon=horizon,
            as_of=day,
            model=await self._model(model),
            held_back=held_back,
            bearish_tested=tested,
            bullish=bullish,
            bearish=bearish,
            nearest=nearest,
            considered=len(rows) - without,
            left_out=Counter(row.reason or "" for row in rows if row.decision == "rejected"),
            without_forecast=without,
            synthetic=self._provider.synthetic,
        )

    async def stages(self) -> Counter[str]:
        """How many registered models of this kind of prices there are in each stage."""
        async with self._sessions() as session:
            found = await session.execute(
                select(ModelRow.stage, func.count())
                .where(ModelRow.is_sample == self._provider.synthetic)
                .group_by(ModelRow.stage)
            )
            return Counter({stage: count for stage, count in found})

    async def why_none(self) -> str:
        """Why no forecast can show yet, in plain words. On sample prices a worker trains one."""
        if not self._provider.synthetic:
            return (
                "No forecast model is in use yet. Whoever runs this server has to train one and "
                "approve it."
            )
        async with self._sessions() as session:
            found = await session.execute(
                select(JobRow.status, JobRow.lease_until).where(JobRow.kind == "sample_model")
            )
            jobs = [(status, lease) for status, lease in found]
        now = datetime.now(UTC)
        if any(status == "running" and lease and lease > now for status, lease in jobs):
            return (
                "The sample models are being trained on the sample prices, two at a time. That "
                "takes some minutes after the first start, and each forecast shows here once its "
                "model is ready."
            )
        if any(status == "failed" for status, _ in jobs):
            return "Training the sample models failed. Ask whoever runs this app to look into it."
        return (
            "No sample model is trained yet, and the training hasn't begun. If this stays, ask "
            "whoever runs this app to check that its background work is running."
        )

    def _of(self, symbol: str, horizon: int | None) -> Any:
        found = select(ForecastRow).where(
            ForecastRow.instrument_id == _EXCHANGE + symbol,
            self._readable(),
        )
        return found if horizon is None else found.where(ForecastRow.horizon == horizon)

    def _readable(self) -> ColumnElement[bool]:
        """From the kind of prices this app shows, by a model that is in the registry."""
        return and_(
            ForecastRow.is_sample == self._provider.synthetic,
            ForecastRow.model_version.in_(select(ModelRow.id)),
        )

    async def _check(self, symbol: str) -> None:
        """Nothing is saved: say whether that is because there is no such stock."""
        listed = await asyncio.to_thread(listings, self._provider)
        if symbol not in {i.symbol for i in listed}:
            raise UnknownSymbol(f"There is no stock called {symbol[:32]} here.")

    async def _models(self, ids: set[str]) -> dict[str, ModelRow]:
        async with self._sessions() as session:
            rows = await session.scalars(select(ModelRow).where(ModelRow.id.in_(ids)))
            return {row.id: row for row in rows}

    @staticmethod
    def _before(first: ForecastRow, second: ForecastRow, models: dict[str, ModelRow]) -> bool:
        def order(row: ForecastRow) -> tuple[int, date, int]:
            return _TRUST[models[row.model_version].stage], row.base_day, row.seq

        return order(first) < order(second)

    async def _model(self, row: ModelRow) -> ForecastModel:
        return ForecastModel.model_validate(
            {
                "id": row.id,
                "stage": row.stage,
                "approved": row.approved,
                "trained_until": row.train_end,
                "synthetic": row.is_sample,
                "test": _test(row.scores),
                "track_record": (await self._score(row.id)).record,
            }
        )

    async def _view(
        self, row: ForecastRow, said: dict[str, Any], models: dict[str, ModelRow]
    ) -> ForecastView:
        scored = await self._score(row.model_version)
        actual = scored.returns.get(row.id)
        chance, spec = said["prob_positive"], said["spec"]
        result = "waiting" if row.target_day > scored.key[0] else "none"
        if actual is not None:
            result = "right" if was_right(chance, actual) else "wrong"
        return ForecastView.model_validate(
            {
                "id": row.id,
                "symbol": row.instrument_id.removeprefix(_EXCHANGE),
                "model_id": row.model_version,
                "model_retired": models[row.model_version].stage == "retired",
                "horizon": spec["horizon"],
                "as_of": row.base_day,
                "target_day": row.target_day,
                "made_at": row.made_at,
                "late": row.late,
                "probability": chance,
                "probability_target": said["prob_target"],
                "probability_loss": said["prob_loss"],
                "target": spec["target"],
                "loss": spec["loss"],
                "expected_return": said["expected_return"],
                "round_trip_cost": said["round_trip_cost"],
                "net_expected_return": said["expected_return"] - said["round_trip_cost"],
                "reasons": _reasons(said),
                "breaks_at": said["reference_close"]
                * (1 - spec["loss"] if said["expected_return"] >= 0 else 1 + spec["loss"]),
                "watched": is_watched(row),
                "left_out": row.reason,
                "result": result,
                "actual_return": actual,
                "synthetic": row.is_sample,
            }
        )

    async def _score(self, model_id: str) -> _Scored:
        """Kept until a new session or a new forecast comes.

        shortcut: reads every forecast of the model once a day. Store the results once that takes
        seconds, which a sample list of 40 stocks never does.
        """
        columns = (
            ForecastRow.id,
            ForecastRow.instrument_id,
            ForecastRow.base_day,
            ForecastRow.target_day,
            ForecastRow.late,
            ForecastRow.payload,
        )
        mine = (ForecastRow.model_version == model_id, ForecastRow.decision != "none")
        last = await asyncio.to_thread(self._provider.last_session)
        async with self._scoring:  # those who ask at the same time share one run
            async with self._sessions() as session:
                count = await session.scalar(select(func.count(ForecastRow.seq)).where(*mine))
                kept = self._scored.get(model_id)
                if kept is not None and kept.key == (last, count):
                    return kept
                rows = (await session.execute(select(*columns).where(*mine))).all()

            def score() -> _Scored:
                saved = [_saved(row) for row in rows]
                found = results(saved, self._provider)
                return _Scored((last, len(rows)), summarise(saved, found, last), found)

            scored = await asyncio.to_thread(score)
            self._scored[model_id] = scored
            return scored


def _plain(symbol: str) -> str:
    return symbol.strip().upper().removeprefix(_EXCHANGE)


def _saved(row: Any) -> Saved:
    said = orjson.loads(row.payload)
    spec = said["spec"]
    return Saved(
        id=row.id,
        instrument_id=row.instrument_id,
        base_day=row.base_day,
        target_day=row.target_day,
        late=row.late,
        probability=said["prob_positive"],
        horizon=spec["horizon"],
        target=spec["target"],
        loss=spec["loss"],
    )


def _rank(payloads: Sequence[str], most: int) -> Any:
    """The order only. Each stock here already passed the model's own limits when it was saved."""
    package = prediction()
    forecasts = [package.Forecast.model_validate_json(payload) for payload in payloads]
    open_limits = package.RankingPolicy(
        max_names=most,
        min_net_return=0,
        bullish_min_prob=0.5,
        bearish_max_prob=0.5,
        bullish_max_prob_loss=1,
        min_median_turnover=0,
        allow_experimental=True,
    )
    return package.rank(forecasts, forecasts[0].spec, open_limits)


def _test(scores: dict[str, Any]) -> dict[str, Any] | None:
    sessions = scores.get("test_sessions")
    if not sessions:
        return None
    # "lightgbm" is the model itself. The others in there are the simple rules it has to beat.
    picks = (scores.get("comparison") or {}).get("lightgbm", {}).get("net_per_period") or {}
    return {
        "sessions": sessions,
        "net_per_period": picks.get("mean"),
        "low": picks.get("low"),
        "high": picks.get("high"),
        "failed_checks": len(scores.get("failed_checks", ())),
    }


def _reasons(said: dict[str, Any]) -> list[dict[str, str]] | None:
    weighed = said.get("top_features")
    if weighed is None:
        return None
    words = prediction().feature_words
    return [
        {
            "measure": words(one["name"]),
            "effect": "raised" if one["weight"] > 0 else "lowered",
        }
        for one in weighed
    ]
