"""Walk-forward testing: train on the past, forecast the next block, move forward.

Every number in the report comes from predictions on sessions the model had not seen. Confidence
ranges use a block bootstrap over sessions, because stocks on one day move together and
neighbouring labels overlap.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import Field

from .baselines import RULES
from .costs import CostSettings, round_trip_cost
from .data import NotEnoughHistory
from .feature_sets import CORE, FeatureSet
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
from .rules import BLOCK_HORIZONS, CONFIDENCE, MAX_CALIBRATION_ERROR, MIN_BLOCKS
from .splits import walk_forward_folds
from .types import (
    PROBABILITY_HEADS,
    ForecastSpec,
    Head,
    RankingPolicy,
    Record,
    ReleaseCheck,
)

MODEL = "lightgbm"
BASELINES = ("base_rate", *RULES, "linear")
# Holding every stock makes no forecast, so only its return can be compared.
EQUAL_WEIGHT = "equal_weight"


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
    features: FeatureSet = Field(default=CORE, description="Which set of ``feature_sets``")
    most_stocks: int | None = Field(
        default=None,
        ge=2,
        description="The data held this many of the most traded stocks, see ``universe``. "
        "Forecasts need the same choice. None is every stock",
    )


def head_factories(settings: TrainSettings, threads: int) -> dict[str, Any]:
    return {
        MODEL: lambda: LightGbmHead(settings.lightgbm, settings.seed, threads),
        "base_rate": BaseRateHead,
        **RULES,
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
    """Walk-forward predictions of the model and the baselines, one row per test forecast."""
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
            if model_name == MODEL:
                part["unusual"] = [bool(odd) for odd in model.seen.unusual(x.iloc[fold.test])]
            for head, values in model.predict(x.iloc[fold.test]).items():
                part[f"{model_name}.{head.value}"] = values
        parts.append(part)
    if not parts:
        raise NotEnoughHistory(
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
    for name, rule in RULES.items():
        tested[f"{name}.signal"] = rule().signal(context)
    return tested.drop(columns="row")


def block_length(horizon: int) -> int:
    """Long enough to keep the overlap between neighbouring labels together."""
    return BLOCK_HORIZONS * horizon


def block_bootstrap(
    daily: np.ndarray, block: int, rounds: int, seed: int, level: float = CONFIDENCE
) -> tuple[float, float, float]:
    """Mean of a daily series with a confidence range that respects its autocorrelation.

    The range is NaN below ``MIN_BLOCKS`` blocks, so that every check built on it fails.
    """
    values = daily[np.isfinite(daily)]
    n = len(values)
    block = max(block, 1)
    if n < MIN_BLOCKS * block:
        return float(values.mean()) if n else float("nan"), float("nan"), float("nan")
    means = values[_block_draws(n, block, rounds, seed)].mean(axis=1)
    lower, upper = np.quantile(means, [(1 - level) / 2, (1 + level) / 2])
    return float(values.mean()), float(lower), float(upper)


def _block_draws(n: int, block: int, rounds: int, seed: int) -> np.ndarray:
    """``rounds`` resamples of ``n`` sessions, made of runs of ``block`` sessions."""
    starts = np.random.default_rng(seed).integers(0, n, size=(rounds, -(-n // block)))
    return np.asarray((starts[:, :, None] + np.arange(block)).reshape(rounds, -1)[:, :n] % n)


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 10) -> tuple[float, list[dict[str, Any]]]:
    """Expected calibration error, and a forecast against actual table by equal-size groups.

    Equal forecasts always share a group, so a group can be larger than the others.
    """
    table, error = [], 0.0
    for part in _equal_groups(p, bins):
        said, happened = float(p[part].mean()), float(y[part].mean())
        error += len(part) / len(p) * abs(said - happened)
        table.append({"forecast": said, "actual": happened, "count": len(part)})
    return error, table


def _equal_groups(p: np.ndarray, bins: int) -> list[np.ndarray]:
    """Row numbers of each group, lowest forecasts first."""
    order = np.argsort(p, kind="stable")
    ordered = p[order]
    group = np.searchsorted(ordered, ordered, side="left") * bins // max(len(p), 1)
    parts = np.split(order, np.flatnonzero(np.diff(group)) + 1)
    return [part for part in parts if len(part)]


def calibration_table(
    p: np.ndarray, y: np.ndarray, session: np.ndarray, *, block: int, rounds: int, seed: int
) -> tuple[float, list[dict[str, Any]]]:
    """``reliability`` with the forecasts each group holds and a range for what happened.

    ``low`` and ``high`` hold the actual rate with 90% confidence. They are NaN when there are too
    few sessions to say.
    """
    error, table = reliability(p, y)
    sessions, at = np.unique(session, return_inverse=True)
    n = len(sessions)
    draws = _block_draws(n, block, rounds, seed) if n >= MIN_BLOCKS * block else None
    for row, part in zip(table, _equal_groups(p, 10), strict=True):
        row |= {"from": float(p[part].min()), "to": float(p[part].max())}
        low = high = float("nan")
        if draws is not None:
            count = np.bincount(at[part], minlength=n)[draws].sum(axis=1)
            hits = np.bincount(at[part], weights=y[part], minlength=n)[draws].sum(axis=1)
            low, high = np.quantile(hits[count > 0] / count[count > 0], [0.05, 0.95])
        row |= {"low": float(low), "high": float(high)}
    return error, table


def past_range(table: list[dict[str, Any]], p: float) -> tuple[float, float] | None:
    """What happened in the tests when the forecast was about ``p``, widened to hold ``p``."""
    group = max((r for r in table if r["from"] <= p), key=lambda r: r["from"], default=table[0])
    if group["low"] is None:
        return None
    return min(group["low"], p), max(group["high"], p)


def log_loss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per row. Unlike the squared error it punishes a wrong certainty without limit."""
    said = np.where(y > 0, p, 1 - p)
    return np.asarray(-np.log(np.maximum(said, 1e-15)))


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
    # No forecast is given for such a stock, so it can't be on a list either.
    chosen["side"] = chosen["side"].where(~tested["unusual"], 0)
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


def simulate_rule(tested: pd.DataFrame, policy: RankingPolicy, signal: str | None) -> pd.Series:
    """Net result per session of a rule that spends as much per session as the model may.

    It buys the ``max_names`` stocks with the highest signal, or an equal part of every stock when
    ``signal`` is None. Only stocks that trade enough count. Unfilled orders stay in cash.
    """
    rows = tested[tested["median_turnover"] >= policy.min_median_turnover]
    if signal is not None:
        rows = rows[rows[signal].notna()]
        rows = rows.sort_values(["session", signal], ascending=[True, False], kind="stable")
        rows = rows.groupby("session").head(policy.max_names)
    gain = (rows["ret"].fillna(0.0) - rows["cost"]).where(rows["entry_filled"], 0.0)
    by_session = gain.groupby(rows["session"])
    net = by_session.mean() if signal is None else by_session.sum() / policy.max_names
    return net.reindex(np.sort(tested["session"].unique()), fill_value=0.0)


def _net_results(tested: pd.DataFrame, spec: ForecastSpec, policy: RankingPolicy) -> pd.DataFrame:
    """Net result per session: the model first, then every baseline."""
    net = {
        m: simulate_picks(tested, spec, policy, m)["net"] for m in (MODEL, "base_rate", "linear")
    }
    net |= {name: simulate_rule(tested, policy, f"{name}.signal") for name in RULES}
    net[EQUAL_WEIGHT] = simulate_rule(tested, policy, None)
    return pd.DataFrame(net)[[MODEL, *BASELINES, EQUAL_WEIGHT]]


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
    part: pd.DataFrame, rows: pd.DataFrame, correlation: pd.DataFrame, net: pd.DataFrame
) -> dict[str, Any]:
    """One walk-forward period: what was trained on, what was tested and how it went."""
    first = part.iloc[0]
    start, end = part["session"].min(), part["session"].max()
    known = rows[rows["fold"] == first["fold"]]
    base = Head.PROB_POSITIVE
    gain = _squared_error(known, "base_rate", base) - _squared_error(known, MODEL, base)
    ranked = correlation.reindex(known["session"].unique()).mean()
    earned = net.loc[start:end].mean()
    return {
        "period": int(first["fold"]),
        **{k: first[k].date().isoformat() for k in ("train_start", "train_end", "train_label_end")},
        "test_start": start.date().isoformat(),
        "test_end": end.date().isoformat(),
        "test_forecasts": len(known),
        "rank_correlation": float(ranked[MODEL]),
        "prob_positive_improvement_over_base_rate": float(gain.mean()),
        "net_per_period": float(earned[MODEL]),
        "compared": {
            name: {
                "brier_score": _score(known, name, _squared_error),
                "log_loss": _score(known, name, _log_loss),
                "rank_correlation": float(ranked.get(name, np.nan)),
                "net_per_period": float(earned[name]),
            }
            for name in net.columns
        },
    }


def _log_loss(rows: pd.DataFrame, model: str, head: Head) -> pd.Series:
    p, y = rows[f"{model}.{head.value}"].to_numpy(), rows[LABEL_OF[head]].to_numpy()
    return pd.Series(log_loss(p, y), index=rows.index)


def _score(
    rows: pd.DataFrame, model: str, score: Callable[[pd.DataFrame, str, Head], pd.Series]
) -> float | None:
    """The average for the chance of a gain. Equal weight does not forecast one."""
    if model == EQUAL_WEIGHT:
        return None
    return float(score(rows, model, Head.PROB_POSITIVE).mean())


def build_report(
    tested: pd.DataFrame, spec: ForecastSpec, settings: TrainSettings
) -> dict[str, Any]:
    """Score out-of-sample predictions. Contains only JSON types."""
    rows = tested[tested["ret"].notna()].reset_index(drop=True)
    if rows.empty:
        raise NotEnoughHistory("no test forecast has a known result yet")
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
            entry["calibration_error"], entry["reliability"] = calibration_table(
                p,
                y,
                session.to_numpy(),
                block=block,
                rounds=settings.bootstrap_rounds,
                seed=settings.seed,
            )
            entry["actual_rate"] = float(y.mean())
            entry["log_loss"] = {
                m: float(_log_loss(rows, m, head).mean()) for m in (MODEL, *BASELINES)
            }
        heads[head.value] = entry

    by_model = pd.DataFrame(
        {
            # Calibration can flatten a rule's forecasts, so rank by what the rule says.
            m: _daily_rank_correlation(
                rows, f"{m}.signal" if m in RULES else f"{m}.{Head.EXPECTED_RETURN.value}"
            )
            for m in (MODEL, *BASELINES)
        }
    )
    correlation = by_model[MODEL]

    def interval(values: pd.Series) -> dict[str, float]:
        return _range(
            block_bootstrap(values.to_numpy(), block, settings.bootstrap_rounds, settings.seed)
        )

    # Leave out the last sessions, whose holding period runs past the end of the data.
    last_known = tested.loc[tested["ret"].notna(), "session"].max()
    finished = tested[tested["session"] <= last_known]
    daily = simulate_picks(finished, spec, settings.policy)
    net = _net_results(finished, spec, settings.policy)
    over_baseline = {b: interval(net[MODEL] - net[b]) for b in net.columns.drop(MODEL)}
    comparison = {
        name: {
            "brier_score": _score(rows, name, _squared_error),
            "log_loss": _score(rows, name, _log_loss),
            "rank_correlation": interval(by_model[name]) if name in by_model else None,
            "net_per_period": interval(net[name]),
        }
        for name in net.columns
    }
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
    periods = [_period(part, rows, by_model, net) for _, part in tested.groupby("fold")]
    result: dict[str, Any] = clean_json(
        {
            "test_start": tested["session"].min().date().isoformat(),
            "test_end": tested["session"].max().date().isoformat(),
            "folds": int(tested["fold"].nunique()),
            "test_sessions": int(session.nunique()),
            "test_forecasts": len(rows),
            "forecasts_without_result": int(tested["ret"].isna().sum()),
            "unusual_inputs": int(tested["unusual"].sum()),
            "heads": heads,
            "rank_correlation": interval(correlation),
            "comparison": comparison,
            "portfolio": _portfolio(daily, spec.horizon, block, settings)
            | {"net_over_baseline": over_baseline},
            "regimes": regimes,
            "periods": periods,
        }
    )
    return result


def promotion_checks(report: dict[str, Any]) -> tuple[ReleaseCheck, ...]:
    """Yes or no with a reason for each: is the model better than every simple rule?

    All must pass. The model must beat each baseline after costs, over the whole test and in most
    of its periods, forecast better, and show probabilities that match what happened.
    """
    checks: list[ReleaseCheck] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append(ReleaseCheck(name=name, passed=bool(passed), detail=detail))

    def number(value: float | None) -> float:
        return float("nan") if value is None else value

    for head in Head:
        scores = report["heads"][head.value]
        for baseline in BASELINES:
            low = number(scores["improvement"][baseline]["low"])
            add(
                f"{head.value}_beats_{baseline}",
                low > 0,
                f"low end of the improvement in squared error is {low:.8f}, need above 0",
            )
        if head in PROBABILITY_HEADS:
            error, table = number(scores["calibration_error"]), scores["reliability"]
            add(
                f"{head.value}_calibrated",
                bool(table) and error <= MAX_CALIBRATION_ERROR,
                f"average gap between forecast and actual is {error:.3f} over {len(table)} "
                f"groups, limit {MAX_CALIBRATION_ERROR}",
            )
    for baseline, gain in report["portfolio"]["net_over_baseline"].items():
        low = number(gain["low"])
        add(
            f"beats_{baseline}_after_costs",
            low > 0,
            f"low end of net return per period over the baseline is {low:.5f}, need above 0",
        )
        periods = [p["compared"] for p in report["periods"]]
        won = sum(
            number(p[MODEL]["net_per_period"]) > number(p[baseline]["net_per_period"])
            for p in periods
        )
        add(
            f"beats_{baseline}_in_most_periods",
            2 * won > len(periods),
            f"earned more after costs in {won} of {len(periods)} test periods, need more than half",
        )
    return tuple(checks)


def clean_json(value: Any) -> Any:
    """Replace NaN and infinity with None so that the report is valid JSON."""
    if isinstance(value, dict):
        return {k: clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value
