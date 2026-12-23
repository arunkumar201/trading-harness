"""Bullish and bearish lists. An empty list is a normal answer."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from .types import Forecast, ForecastSpec, ModelStatus, RankedStock, Ranking, RankingPolicy


def select(rows: pd.DataFrame, spec: ForecastSpec, policy: RankingPolicy) -> pd.DataFrame:
    """Apply the limits to many stocks. The back-test and the live ranking both use this.

    Needs columns expected_return, prob_positive, prob_loss, cost, median_turnover and
    daily_volatility. Returns ``side`` (1, -1 or 0), ``score`` and the first failed limit.
    """
    gain = rows["expected_return"].to_numpy(dtype="float64")
    cost = rows["cost"].to_numpy(dtype="float64")
    chance = rows["prob_positive"].to_numpy(dtype="float64")
    risk = np.maximum(rows["daily_volatility"].to_numpy(dtype="float64"), 1e-4)
    risk = risk * np.sqrt(spec.horizon)
    up = gain >= 0
    # A fall is only worth reporting when it is larger than the cost of acting on it.
    net = np.where(up, gain - cost, gain + cost)
    needed = ["expected_return", "prob_positive", "prob_loss", "cost"]
    needed += ["median_turnover", "daily_volatility"]
    failed = np.select(
        [
            # Every comparison with NaN is False, so such a row would pass all the limits below.
            ~np.isfinite(rows[needed].to_numpy(dtype="float64")).all(axis=1),
            rows["median_turnover"].to_numpy(dtype="float64") < policy.min_median_turnover,
            np.where(up, net < policy.min_net_return, net > -policy.min_net_return),
            np.where(up, chance < policy.bullish_min_prob, chance > policy.bearish_max_prob),
            up & (rows["prob_loss"].to_numpy(dtype="float64") > policy.bullish_max_prob_loss),
        ],
        [
            "missing_numbers",
            "low_liquidity",
            "return_too_small_after_costs",
            "direction_unclear",
            "loss_risk_too_high",
        ],
        default="",
    )
    side = np.where(failed != "", 0, np.where(up, 1, -1))
    return pd.DataFrame({"side": side, "score": net / risk, "failed": failed}, index=rows.index)


def _table(forecasts: Sequence[Forecast]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "instrument_id": [f.instrument_id for f in forecasts],
            "expected_return": [f.expected_return for f in forecasts],
            "prob_positive": [f.prob_positive for f in forecasts],
            "prob_loss": [f.prob_loss for f in forecasts],
            "cost": [f.round_trip_cost for f in forecasts],
            "median_turnover": [f.median_turnover for f in forecasts],
            "daily_volatility": [f.daily_volatility for f in forecasts],
        }
    )


def failed_limits(
    forecasts: Sequence[Forecast], spec: ForecastSpec, policy: RankingPolicy
) -> list[str | None]:
    """For each forecast the first limit it fails, or None if it passes them all."""
    if not forecasts:
        return []
    return [str(name) or None for name in select(_table(forecasts), spec, policy)["failed"]]


def rank(forecasts: Sequence[Forecast], spec: ForecastSpec, policy: RankingPolicy) -> Ranking:
    """Rank forecasts from one session, one model and one spec."""
    if not forecasts:
        return Ranking(
            as_of_session=None,
            spec=spec,
            bullish=(),
            bearish=(),
            considered=0,
            rejected={},
            note="No forecasts are saved for this request.",
            data_kind=None,
            model_status=None,
        )
    first = forecasts[0]
    if any(
        (f.as_of_session, f.model_id, f.spec) != (first.as_of_session, first.model_id, spec)
        for f in forecasts
    ):
        raise ValueError("rank needs forecasts from one session, one model and one spec")

    def result(
        bullish: tuple[RankedStock, ...],
        bearish: tuple[RankedStock, ...],
        rejected: dict[str, int],
        note: str,
    ) -> Ranking:
        return Ranking(
            as_of_session=first.as_of_session,
            spec=spec,
            bullish=bullish,
            bearish=bearish,
            considered=len(forecasts),
            rejected=rejected,
            note=note,
            data_kind=first.data_kind,
            model_status=first.model_status,
        )

    if first.model_status is not ModelStatus.APPROVED and not policy.allow_experimental:
        return result(
            (),
            (),
            {"model_not_approved": len(forecasts)},
            "The model has not passed its release checks, so no stock is ranked.",
        )
    rows = _table(forecasts)
    # Add the name before filtering: assigning to an empty table would bring every row back.
    picked = select(rows, spec, policy).assign(name=rows["instrument_id"])

    def top(side: int) -> tuple[RankedStock, ...]:
        table = picked[picked["side"] == side]
        table = table.sort_values(["score", "name"], ascending=[side < 0, True])
        table = table.head(policy.max_names)
        best = zip(table.index.tolist(), table["score"].tolist(), strict=True)
        return tuple(
            RankedStock(rank=i, score=score, forecast=forecasts[place])
            for i, (place, score) in enumerate(best, start=1)
        )

    bullish, bearish = top(1), top(-1)
    rejected = {str(k): int(n) for k, n in picked["failed"].value_counts().items() if k}
    note = (
        f"{len(bullish)} bullish and {len(bearish)} bearish of {len(forecasts)} stocks passed."
        if bullish or bearish
        else "No stock passed the limits for this session."
    )
    if bearish:
        note += (
            " Bearish means avoid or review; shares cannot be sold short overnight for delivery."
        )
    return result(bullish, bearish, rejected, note)
