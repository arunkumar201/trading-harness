"""One-line trading rules that a model has to beat, behind the interface of the real model.

Each rule reads one feature. The other two baselines, the historical average and the small linear
model, are in ``models.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Self

import numpy as np
import pandas as pd

from .types import Head

_CLIP = 1e-4


@dataclass
class RuleHead:
    """Expects more from a stock with a higher signal. Calibration decides how much more.

    ``fit_model`` shrinks the answers and never turns them round, so a rule that does not work
    ends up at the historical average. A stock without the feature gets that average.
    """

    feature: str
    sign: int
    middle: float = 0.0
    scale: float = 1.0
    average: float = 0.0
    spread: float = 0.0
    head: Head = Head.EXPECTED_RETURN

    def signal(self, x: pd.DataFrame) -> np.ndarray:
        """The higher, the better the rule likes the stock. NaN when it has no opinion."""
        return np.asarray(self.sign * x[self.feature].to_numpy(dtype="float64"))

    def fit(self, x: pd.DataFrame, y: np.ndarray, head: Head) -> Self:
        seen = self.signal(x)
        seen = seen[np.isfinite(seen)]
        if len(seen):
            self.middle, self.scale = float(np.median(seen)), float(seen.std()) + 1e-9
        self.head, self.average, self.spread = head, float(y.mean()), float(y.std())
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        z = np.clip(np.nan_to_num((self.signal(x) - self.middle) / self.scale), -5, 5)
        if self.head is Head.EXPECTED_RETURN:
            return np.asarray(self.average + z * self.spread)
        chance = np.clip(self.average, _CLIP, 1 - _CLIP)
        # A stock that the rule likes should touch its loss level less often.
        toward = -z if self.head is Head.PROB_LOSS else z
        return np.asarray(1 / (1 + (1 - chance) / chance * np.exp(-toward)))


RULES: dict[str, Callable[[], RuleHead]] = {
    # Tomorrow is like today.
    "last_return": partial(RuleHead, "ret_1", 1),
    # The winners of the last 12 months without the newest one.
    "momentum_12_1": partial(RuleHead, "momentum_252_21", 1),
    # Last week's losers come back.
    "reversal": partial(RuleHead, "ret_5", -1),
}

__all__ = ["RULES", "RuleHead"]
