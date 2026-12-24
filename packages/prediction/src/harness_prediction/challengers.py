"""Does a larger set of features earn its place? Both sets are tested on the same periods."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .evaluate import (
    MODEL,
    TrainSettings,
    block_bootstrap,
    block_length,
    clean_json,
    simulate_picks,
)
from .models import LABEL_OF
from .types import ForecastSpec, Head, ReleaseCheck

CHECK = "beats_core_features_after_costs"


def compare(
    challenger: pd.DataFrame, core: pd.DataFrame, spec: ForecastSpec, settings: TrainSettings
) -> dict[str, Any]:
    """How much better the challenger did than the core set, per session. Above 0 is better.

    Both are results of ``out_of_sample`` on the same rows. The ranges are of the difference on
    each session, since two ranges that overlap say little.
    """
    keys = ["instrument_id", "session", "fold"]
    if not challenger[keys].equals(core[keys]):
        raise ValueError("the two sets were not tested on the same stocks and sessions")
    known = challenger["ret"].notna()
    finished = challenger["session"] <= challenger.loc[known, "session"].max()

    def range_of(difference: pd.Series) -> dict[str, float]:
        mean, low, high = block_bootstrap(
            difference.to_numpy(),
            block_length(spec.horizon),
            settings.bootstrap_rounds,
            settings.seed,
        )
        return {"mean": mean, "low": low, "high": high}

    def net(tested: pd.DataFrame) -> pd.Series:
        return simulate_picks(tested[finished], spec, settings.policy)["net"]

    def squared_error(tested: pd.DataFrame, head: Head) -> pd.Series:
        rows = tested[known]
        error = (rows[f"{MODEL}.{head.value}"] - rows[LABEL_OF[head]]) ** 2
        return error.groupby(rows["session"]).mean()

    ours, theirs = net(challenger), net(core)
    result: dict[str, Any] = clean_json(
        {
            "against": "core",
            "sessions": len(ours),
            "net_per_period": {"challenger": float(ours.mean()), "core": float(theirs.mean())},
            "net_gain": range_of(ours - theirs),
            "squared_error_gain": {
                head.value: range_of(squared_error(core, head) - squared_error(challenger, head))
                for head in Head
            },
        }
    )
    return result


def challenger_check(compared: dict[str, Any]) -> ReleaseCheck:
    """The larger set stays only if it earns more after costs. More inputs find more by chance."""
    low = compared["net_gain"]["low"]
    said = "unknown, there are too few sessions" if low is None else f"{low:.5f}"
    return ReleaseCheck(
        name=CHECK,
        passed=low is not None and low > 0,
        detail=f"low end of net return per period over the core features is {said}, need above 0",
    )


__all__ = ["CHECK", "challenger_check", "compare"]
