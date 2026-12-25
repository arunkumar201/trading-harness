"""Saved forecasts as a tool for the chat, each together with its track record."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from harness.calendar import IST
from harness.tools import Health, Tool, ToolInput, ToolResult
from pydantic import Field

from harness_api.db import is_database_down
from harness_api.forecast_reader import ForecastReader
from harness_api.http import DATABASE_DOWN
from harness_api.schemas import (
    ForecastModel,
    ForecastRankings,
    ForecastView,
    NoForecastView,
    RankedForecast,
    TrackRecord,
)

_MOST_RANKED = 5

_STAGE = {
    "active": "in use",
    "shadow": "on trial, not proven",
    "candidate": "not in use",
    "retired": "retired, so don't rely on it",
}


class ForecastInput(ToolInput):
    symbol: str = Field(min_length=1, max_length=40, description="For example RELIANCE.")
    horizon: int | None = Field(
        default=None,
        ge=1,
        le=250,
        description="Trading sessions ahead: 1, 5, 10 or 20. Leave out for every one there is",
    )


class RankingsInput(ToolInput):
    horizon: int = Field(
        default=5, ge=1, le=250, description="Trading sessions ahead: 1, 5, 10 or 20."
    )


class ForecastConnector:
    name = "forecasts"
    title = "Forecasts"

    def __init__(self, reader: ForecastReader) -> None:
        self._reader = reader

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_stock_forecast",
                description="The newest saved forecast for one stock: the chance of a gain, the "
                "model, when it was made, and how many of the model's past forecasts were right. "
                "The only source for a chance. Repeat its track record with it.",
                input_model=ForecastInput,
                handler=self._forecast,
            ),
            Tool(
                name="get_forecast_rankings",
                description="The stocks that the forecast model expects to rise or fall most, "
                "after its limits: the bullish and the bearish list for one horizon, with the "
                "track record of the model. A short or empty list is a normal answer. "
                "Never add a stock.",
                input_model=RankingsInput,
                handler=self._rankings,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        try:
            stages = await self._reader.stages()
        except Exception as error:
            if is_database_down(error):
                return Health.DOWN, DATABASE_DOWN
            raise
        if stages["active"]:
            return Health.OK, f"Models in use: {stages['active']}."
        if stages["shadow"]:
            return Health.DEGRADED, f"Models on trial, none proven yet: {stages['shadow']}."
        return Health.NOT_CONFIGURED, await self._reader.why_none()

    async def _forecast(self, asked: ForecastInput) -> ToolResult:
        found = await self._reader.stock(asked.symbol, asked.horizon)
        models = {model.id: model for model in found.models}
        # As on the screen: with real prices no figure of a model that isn't in use. Sample prices
        # only ever have models on trial, and everything about them is marked as made up.
        shown: list[ForecastView] = []
        held: list[ForecastView] = []
        for view in found.forecasts:
            in_use = models[view.model_id].stage == "active"
            (shown if in_use or found.synthetic else held).append(view)
        said = [_sentence(view, models[view.model_id]) for view in shown]
        said += [_held_back(view, models[view.model_id]) for view in held]
        said += [_refusal(found.symbol, refused) for refused in found.without]
        days = [f.as_of for f in shown] + [w.as_of for w in found.without]
        return ToolResult(
            summary=" ".join(said) or f"No forecast is saved for {found.symbol}.",
            data={
                "symbol": found.symbol,
                "forecasts": [_answer(view, models[view.model_id]) for view in shown],
                "held_back": [
                    {"horizon": view.horizon, "model_stage": models[view.model_id].stage}
                    for view in held
                ],
                "without": [refused.model_dump(mode="json") for refused in found.without],
                "why_none": None if said and not held else await self._reader.why_none(),
            },
            source="Saved forecasts",
            as_of=max(days).isoformat() if days else None,
            synthetic=found.synthetic,
        )

    async def _rankings(self, asked: RankingsInput) -> ToolResult:
        # As on the screen: sample prices only have models on trial, and nothing real to lose.
        found = await self._reader.rankings(
            asked.horizon, allow_experimental=self._reader.synthetic, most=_MOST_RANKED
        )
        data: dict[str, Any] = {}
        if (model := found.model) is not None:
            data["forecasts"] = [
                {"side": side, "symbol": one.forecast.symbol, **_judged(one.forecast, model)}
                for side, stocks in (("bullish", found.bullish), ("bearish", found.bearish))
                for one in stocks
            ]
        return ToolResult(
            summary=_ranking_words(found),
            data={
                **data,
                **found.model_dump(mode="json"),
                "why_none": None if model else await self._reader.why_none(),
            },
            source="Saved forecasts",
            as_of=found.as_of.isoformat() if found.as_of else None,
            synthetic=found.synthetic,
        )


def _judged(view: ForecastView, model: ForecastModel) -> dict[str, Any]:
    """What an answer needs to repeat a chance honestly. ``chat/chances.py`` checks that it did."""
    record = model.track_record
    return {
        "probability": view.probability,
        "net_expected_return": view.net_expected_return,
        "model": model.id,
        "model_stage": model.stage,
        "model_retired": view.model_retired,
        "past_forecasts": record.finished,
        "past_right": record.right,
        "track_record_long_enough": record.enough,
        "track_record": record_words(record),
    }


def _ranking_words(found: ForecastRankings) -> str:
    ahead = _sessions(found.horizon)
    if found.model is None:
        return f"No model has saved a forecast for {ahead} ahead yet."
    stage = _STAGE[found.model.stage]
    if found.held_back:
        return f"No stock is ranked for {ahead} ahead, because the model is {stage}."

    def names(stocks: list[RankedForecast]) -> str:
        said = [f"{one.forecast.symbol} ({one.forecast.probability:.0%})" for one in stocks]
        return ", ".join(said) or "none"

    return (
        f"For {ahead} ahead, of {found.considered} stocks checked. Bullish: "
        f"{names(found.bullish)}. Bearish: {names(found.bearish)}. The figure is the chance of a "
        f"gain before costs. The model is {stage}. {record_words(found.model.track_record)}"
    )


def _answer(view: ForecastView, model: ForecastModel) -> dict[str, Any]:
    record = model.track_record
    return {
        **view.model_dump(mode="json", exclude={"id", "symbol", "model_id"}),
        "model": model.id,
        "model_stage": model.stage,
        "past_forecasts": record.finished,
        "past_right": record.right,
        "right_share": record.right_share,
        "track_record_long_enough": record.enough,
        "track_record": record_words(record),
    }


def record_words(record: TrackRecord) -> str:
    """How often such forecasts were right, in words that never sound surer than the numbers."""
    if not record.finished:
        return "None of this model's forecasts is finished yet, so it has no track record."
    right = f"{record.right} of its {record.finished} finished forecasts were right"
    if not record.enough:
        return f"The track record is too short to judge it: {right}, and it takes {record.needed}."
    days = "1 day" if record.sessions == 1 else f"{record.sessions} different days"
    return f"Track record: {right} ({record.right_share:.1%}), on {days}."


def _sentence(view: ForecastView, model: ForecastModel) -> str:
    made = view.made_at.astimezone(IST)
    late = " It was made late, so it is not a live forecast." if view.late else ""
    return (
        f"{view.symbol} over {_sessions(view.horizon)}: {view.probability:.1%} chance of a gain "
        f"before costs. Model {model.id} ({_STAGE[model.stage]}), made {made:%Y-%m-%d %H:%M} IST."
        f"{late} {record_words(model.track_record)}{_reasons(view)}"
    )


def _held_back(view: ForecastView, model: ForecastModel) -> str:
    return (
        f"{view.symbol} over {_sessions(view.horizon)}: there is a forecast, but its model is "
        f"{_STAGE[model.stage]}. It is not approved for use, so its figures are left out."
    )


def _sessions(count: int) -> str:
    return "1 session" if count == 1 else f"{count} sessions"


def _reasons(view: ForecastView) -> str:
    if not view.reasons:
        return ""
    said = "; ".join(f"{one.measure.lower()} ({one.effect} it)" for one in view.reasons)
    return f" What weighed most in the model's chance: {said}."


def _refusal(symbol: str, refused: NoForecastView) -> str:
    return (
        f"{symbol} over {_sessions(refused.horizon)}: model {refused.model_id} gave no forecast on "
        f"{refused.as_of}, because of this: {refused.reason}."
    )
