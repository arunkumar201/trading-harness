"""Walk-forward testing: train on the past, forecast the next block, move forward.

Every number in the report comes from predictions on sessions the model had not seen. Confidence
ranges use a block bootstrap over sessions, because stocks on one day move together and
neighbouring labels overlap.
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import Field

from .costs import CostSettings, round_trip_cost
from .labels import LABEL_COLUMNS
from .models import (
    LABEL_OF,
    BaseRateHead,
    LightGbmHead,
    LightGbmSettings,
    LinearHead,
    fit_model,
)
from .ranking import select
from .splits import walk_forward_folds
from .types import PROBABILITY_HEADS, ForecastSpec, Head, RankingPolicy, Record

MODEL = "lightgbm"
BASELINES = ("base_rate", "linear")
# A block bootstrap over fewer blocks than this gives ranges that are far too narrow.
MIN_BLOCKS = 20


class TrainSettings(Record):
    """Everything that changes a trained model or its test. Saved with the model."""

    min_train_sessions: int = Field(default=500, ge=20)
    test_sessions: int = Field(default=60, ge=1)
    max_train_sessions: int | None = Field(default=None, ge=20)
    embargo_sessions: int = Field(default=0, ge=0, description="Never less than the horizon")
    calibration_blocks: int = Field(default=3, ge=2, le=10)
    calibration_method: Literal["sigmoid", "isotonic"] = "sigmoid"
    lightgbm: LightGbmSettings = LightGbmSettings()
    costs: CostSettings = CostSettings()
    policy: RankingPolicy = RankingPolicy(allow_experimental=True)
    bootstrap_rounds: int = Field(default=1000, ge=100)
    seed: int = 7


def head_factories(settings: TrainSettings, threads: int) -> dict[str, Any]:
    return {
        MODEL: lambda: LightGbmHead(settings.lightgbm, settings.seed, threads),
        "base_rate": BaseRateHead,
        "linear": LinearHead,
    }


def out_of_sample(
    frame: pd.DataFrame,
    labels: pd.DataFrame,
    names: tuple[str, ...],
    calendar: np.ndarray,
    embargo: int,
    settings: TrainSettings,
    threads: int,
) -> pd.DataFrame:
    """Walk-forward predictions of the model and both baselines, one row per test forecast."""
    session = frame["session"].to_numpy()
    folds = walk_forward_folds(
        session,
        labels["label_end"].where(labels["ret"].notna()).to_numpy(),
        calendar,
        min_train=settings.min_train_sessions,
        test_size=settings.test_sessions,
        embargo=embargo,
        max_train=settings.max_train_sessions,
    )
    x = frame.loc[:, list(names)]
    parts = []
    for number, fold in enumerate(folds):
        part = pd.DataFrame(
            {
                "row": fold.test,
                "fold": number,
                "train_start": session[fold.train].min(),
                "train_end": session[fold.train].max(),
                "train_label_end": labels["label_end"].iloc[fold.train].max(),
            }
        )
        for model_name, factory in head_factories(settings, threads).items():
            model = fit_model(
                factory,
                x.iloc[fold.train],
                labels.iloc[fold.train],
                session[fold.train],
                calendar,
                calibration_blocks=1 if model_name == "base_rate" else settings.calibration_blocks,
                embargo=embargo,
                method=settings.calibration_method,
            )
            for head, values in model.predict(x.iloc[fold.test]).items():
                part[f"{model_name}.{head.value}"] = values
        parts.append(part)
    if not parts:
        raise ValueError(
            f"not enough history: need more than {settings.min_train_sessions} sessions"
        )
    tested = pd.concat(parts, ignore_index=True)
    context = frame.iloc[tested["row"].to_numpy()].reset_index(drop=True)
    keep = ["instrument_id", "session", "regime", "median_turnover", "daily_volatility"]
    truth = labels.iloc[tested["row"].to_numpy()].reset_index(drop=True)
    tested = pd.concat([context[keep], truth[list(LABEL_COLUMNS)], tested], axis=1)
    tested["cost"] = round_trip_cost(
        tested["instrument_id"],
        tested["session"],
        tested["median_turnover"],
        tested["daily_volatility"],
        settings.costs,
    )
    return tested.drop(columns="row")


def block_length(horizon: int) -> int:
    """Long enough to keep the overlap between neighbouring labels together."""
    return 2 * horizon


def block_bootstrap(
    daily: np.ndarray, block: int, rounds: int, seed: int, level: float = 0.9
) -> tuple[float, float, float]:
    """Mean of a daily series with a confidence range that respects its autocorrelation.

    The range is NaN below ``MIN_BLOCKS`` blocks, so that every check built on it fails.
    """
    values = daily[np.isfinite(daily)]
    n = len(values)
    block = max(block, 1)
    if n < MIN_BLOCKS * block:
        return float(values.mean()) if n else float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(rounds, -(-n // block)))
    index = (starts[:, :, None] + np.arange(block)).reshape(rounds, -1)[:, :n] % n
    means = values[index].mean(axis=1)
    lower, upper = np.quantile(means, [(1 - level) / 2, (1 + level) / 2])
    return float(values.mean()), float(lower), float(upper)


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 10) -> tuple[float, list[dict[str, Any]]]:
    """Expected calibration error, and a forecast against actual table by equal-size groups.

    Equal forecasts always share a group, so a group can be larger than the others.
    """
    order = np.argsort(p, kind="stable")
    ordered = p[order]
    group = np.searchsorted(ordered, ordered, side="left") * bins // max(len(p), 1)
    table, error = [], 0.0
    for part in np.split(order, np.flatnonzero(np.diff(group)) + 1):
        if len(part) == 0:
            continue
        said, happened = float(p[part].mean()), float(y[part].mean())
        error += len(part) / len(p) * abs(said - happened)
        table.append({"forecast": said, "actual": happened, "count": len(part)})
    return error, table


def _daily_rank_correlation(rows: pd.DataFrame, column: str) -> pd.Series:
    ranks = rows[[column, "ret"]].groupby(rows["session"]).rank()
    ranks["session"] = rows["session"]
    means = ranks.groupby("session")[[column, "ret"]].transform("mean")
    a, b = ranks[column] - means[column], ranks["ret"] - means["ret"]
    sums = pd.DataFrame({"ab": a * b, "aa": a * a, "bb": b * b}).groupby(ranks["session"]).sum()
    size = np.sqrt(sums["aa"] * sums["bb"])
    result: pd.Series = (sums["ab"] / size.where(size > 0)).astype("float64")
    return result


def _range(values: tuple[float, float, float]) -> dict[str, float]:
    return {"mean": values[0], "low": values[1], "high": values[2]}


def simulate_picks(
    tested: pd.DataFrame, spec: ForecastSpec, policy: RankingPolicy, model: str = MODEL
) -> pd.DataFrame:
    """Buy the bullish list each session and hold to the horizon.

    Each name gets 1 / max_names of the money; unused money and unfilled orders stay in cash.
    One row per session, with the result of the money put to work on that session.
    """
    rows = pd.DataFrame(
        {
            "session": tested["session"],
            "ret": tested["ret"],
            "cost": tested["cost"],
            "filled": tested["entry_filled"],
            "expected_return": tested[f"{model}.{Head.EXPECTED_RETURN.value}"],
            "prob_positive": tested[f"{model}.{Head.PROB_POSITIVE.value}"],
            "prob_loss": tested[f"{model}.{Head.PROB_LOSS.value}"],
            "median_turnover": tested["median_turnover"],
            "daily_volatility": tested["daily_volatility"],
        }
    )
    chosen = select(rows, spec, policy)
    rows["score"] = chosen["score"]
    all_sessions = rows.groupby("session")["ret"].mean().rename("universe")
    picks = rows[chosen["side"] == 1].sort_values(["session", "score"], ascending=[True, False])
    picks = picks.groupby("session").head(policy.max_names)
    bought = picks[picks["filled"]]
    weight = 1 / policy.max_names
    by_session = bought.groupby("session")
    out = all_sessions.to_frame()
    out["picks"] = picks.groupby("session").size()
    out["unfilled"] = (~picks["filled"]).groupby(picks["session"]).sum()
    out["unresolved"] = bought["ret"].isna().groupby(bought["session"]).sum()
    # An open position without a known result is counted at zero gain but still pays its costs.
    out["gross"] = by_session["ret"].sum() * weight
    out["cost"] = by_session["cost"].sum() * weight
    out = out.fillna({k: 0 for k in ("picks", "unfilled", "unresolved", "gross", "cost")})
    out["net"] = out["gross"] - out["cost"]
    out["pick_mean"] = by_session["ret"].mean() - by_session["cost"].mean()
    out["excess"] = out["pick_mean"] - out["universe"]
    # The bearish list says "avoid these": it is right when they do worse than the rest.
    avoid = rows[chosen["side"] == -1].sort_values(["session", "score"])
    avoid = avoid.groupby("session").head(policy.max_names)
    out["bearish_lag"] = out["universe"] - avoid.groupby("session")["ret"].mean()
    return out


def _portfolio(daily: pd.DataFrame, horizon: int, block: int, s: TrainSettings) -> dict[str, Any]:
    """Average over every possible start day, so the result does not hang on a lucky one."""
    growth, falls = [], []
    for offset in range(min(horizon, len(daily))):
        path = (1 + daily["net"].to_numpy()[offset::horizon]).cumprod()
        years = len(path) * horizon / 250
        growth.append(max(path[-1], 1e-9) ** (1 / years) - 1)
        peak = np.maximum.accumulate(np.concatenate([[1.0], path]))
        falls.append(float((np.concatenate([[1.0], path]) / peak - 1).min()))
    return {
        "annual_net_return": float(np.mean(growth)),
        "annual_net_return_worst_start": float(np.min(growth)),
        "max_drawdown": float(np.mean(falls)),
        "net_per_period": _range(
            block_bootstrap(daily["net"].to_numpy(), block, s.bootstrap_rounds, s.seed)
        ),
        "gross_per_period": float(daily["gross"].mean()),
        "cost_per_period": float(daily["cost"].mean()),
        "universe_per_period": float(daily["universe"].mean()),
        "pick_excess_over_universe": _range(
            block_bootstrap(daily["excess"].to_numpy(), block, s.bootstrap_rounds, s.seed)
        ),
        "bearish_lag_universe": _range(
            block_bootstrap(daily["bearish_lag"].to_numpy(), block, s.bootstrap_rounds, s.seed)
        ),
        "sessions": len(daily),
        "sessions_without_picks": int((daily["picks"] == 0).sum()),
        "picks": int(daily["picks"].sum()),
        "unfilled_orders": int(daily["unfilled"].sum()),
        "unresolved_positions": int(daily["unresolved"].sum()),
    }


def _squared_error(rows: pd.DataFrame, model: str, head: Head) -> pd.Series:
    return (rows[f"{model}.{head.value}"] - rows[LABEL_OF[head]]) ** 2


def _period(
    part: pd.DataFrame, rows: pd.DataFrame, correlation: pd.Series, daily: pd.DataFrame
) -> dict[str, Any]:
    """One walk-forward period: what was trained on, what was tested and how it went."""
    first = part.iloc[0]
    start, end = part["session"].min(), part["session"].max()
    known = rows[rows["fold"] == first["fold"]]
    base = Head.PROB_POSITIVE
    gain = _squared_error(known, "base_rate", base) - _squared_error(known, MODEL, base)
    return {
        "period": int(first["fold"]),
        **{k: first[k].date().isoformat() for k in ("train_start", "train_end", "train_label_end")},
        "test_start": start.date().isoformat(),
        "test_end": end.date().isoformat(),
        "test_forecasts": len(known),
        "rank_correlation": float(correlation.reindex(known["session"].unique()).mean()),
        "prob_positive_improvement_over_base_rate": float(gain.mean()),
        "net_per_period": float(daily.loc[start:end, "net"].mean()),
    }


def build_report(
    tested: pd.DataFrame, spec: ForecastSpec, settings: TrainSettings
) -> dict[str, Any]:
    """Score out-of-sample predictions. Contains only JSON types."""
    rows = tested[tested["ret"].notna()].reset_index(drop=True)
    if rows.empty:
        raise ValueError("no test forecast has a known result yet")
    block = block_length(spec.horizon)
    session = rows["session"]
    heads: dict[str, Any] = {}
    for head in Head:
        error = {m: _squared_error(rows, m, head) for m in (MODEL, *BASELINES)}
        entry: dict[str, Any] = {
            "mean_squared_error": {m: float(e.mean()) for m, e in error.items()},
            "improvement": {},
        }
        for baseline in BASELINES:
            gain = (error[baseline] - error[MODEL]).groupby(session).mean().to_numpy()
            entry["improvement"][baseline] = _range(
                block_bootstrap(gain, block, settings.bootstrap_rounds, settings.seed)
            )
        if head in PROBABILITY_HEADS:
            p = rows[f"{MODEL}.{head.value}"].to_numpy()
            y = rows[LABEL_OF[head]].to_numpy()
            entry["calibration_error"], entry["reliability"] = reliability(p, y)
            entry["actual_rate"] = float(y.mean())
        heads[head.value] = entry

    correlation = _daily_rank_correlation(rows, f"{MODEL}.{Head.EXPECTED_RETURN.value}")
    # Leave out the last sessions, whose holding period runs past the end of the data.
    last_known = tested.loc[tested["ret"].notna(), "session"].max()
    finished = tested[tested["session"] <= last_known]
    daily = simulate_picks(finished, spec, settings.policy)
    over_baseline = {}
    for baseline in BASELINES:
        other = simulate_picks(finished, spec, settings.policy, baseline)
        gain = (daily["net"] - other["net"]).to_numpy()
        over_baseline[baseline] = _range(
            block_bootstrap(gain, block, settings.bootstrap_rounds, settings.seed)
        )
    regime_of = tested.groupby("session")["regime"].first()
    regimes: dict[str, Any] = {}
    base = Head.PROB_POSITIVE
    for name, part in rows.groupby("regime"):
        days = daily[regime_of.reindex(daily.index) == name]
        regimes[str(name)] = {
            "sessions": int(part["session"].nunique()),
            "forecasts": len(part),
            "rank_correlation": float(correlation.reindex(part["session"].unique()).mean()),
            "prob_positive_improvement_over_base_rate": float(
                (_squared_error(part, "base_rate", base) - _squared_error(part, MODEL, base)).mean()
            ),
            "actual_positive_rate": float(part["positive"].mean()),
            "net_per_period": float(days["net"].mean()) if len(days) else None,
            "picks": int(days["picks"].sum()),
        }
    periods = [_period(part, rows, correlation, daily) for _, part in tested.groupby("fold")]
    result: dict[str, Any] = clean_json(
        {
            "test_start": tested["session"].min().date().isoformat(),
            "test_end": tested["session"].max().date().isoformat(),
            "folds": int(tested["fold"].nunique()),
            "test_sessions": int(session.nunique()),
            "test_forecasts": len(rows),
            "forecasts_without_result": int(tested["ret"].isna().sum()),
            "heads": heads,
            "rank_correlation": _range(
                block_bootstrap(
                    correlation.to_numpy(), block, settings.bootstrap_rounds, settings.seed
                )
            ),
            "portfolio": _portfolio(daily, spec.horizon, block, settings)
            | {"net_over_baseline": over_baseline},
            "regimes": regimes,
            "periods": periods,
        }
    )
    return result


def clean_json(value: Any) -> Any:
    """Replace NaN and infinity with None so that the report is valid JSON."""
    if isinstance(value, dict):
        return {k: clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value
