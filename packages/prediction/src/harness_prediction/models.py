"""The LightGBM model and the two simple models it has to beat.

Each model has four separate heads. Probabilities are calibrated on purged out-of-fold
predictions from inside the training period. Models are saved as text and JSON, never pickle.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol, Self, cast

import lightgbm as lgb
import numpy as np
import pandas as pd
from pydantic import Field

# The workspace's mypy settings have no exception for scikit-learn, which ships no types.
from sklearn.isotonic import IsotonicRegression  # type: ignore[import-untyped, unused-ignore]
from sklearn.linear_model import (  # type: ignore[import-untyped, unused-ignore]
    LogisticRegression,
    Ridge,
)

from .splits import purged_blocks
from .types import PROBABILITY_HEADS, FeatureWeight, Head, Record

LABEL_OF: dict[Head, str] = {
    Head.EXPECTED_RETURN: "ret",
    Head.PROB_POSITIVE: "positive",
    Head.PROB_TARGET: "target_hit",
    Head.PROB_LOSS: "loss_hit",
}
_CLIP = 1e-4
# Below this many rows an isotonic curve follows the noise, so the two-parameter curve is used.
MIN_ISOTONIC_ROWS = 1000
# How far outside the training values an input may lie, as a share of their whole width.
_ROOM = 0.25
# A feature that was missing less often than this in training is unusual when it is missing.
_RARELY_MISSING = 0.01
_FEW = (
    "ret_5",
    "ret_20",
    "momentum_60_5",
    "vol_20",
    "range_vol_20",
    "volume_ratio_20",
    "market_ret_20",
    "market_vol_20",
)

Predictions = dict[Head, np.ndarray]


class LightGbmSettings(Record):
    """Small, strongly regularised trees, because daily returns are mostly noise."""

    trees: int = Field(default=200, ge=1, le=5000)
    learning_rate: float = Field(default=0.03, gt=0, le=1)
    num_leaves: int = Field(default=15, ge=2, le=1024)
    min_data_in_leaf: int = Field(default=200, ge=1)
    feature_fraction: float = Field(default=0.5, gt=0, le=1)
    bagging_fraction: float = Field(default=0.7, gt=0, le=1)
    lambda_l2: float = Field(default=10.0, ge=0)


class HeadModel(Protocol):
    """One raw, uncalibrated head."""

    def fit(self, x: pd.DataFrame, y: np.ndarray, head: Head) -> Self: ...
    def predict(self, x: pd.DataFrame) -> np.ndarray: ...


def _clip_tails(y: np.ndarray) -> np.ndarray:
    """Limit extreme training returns. Test returns are never touched."""
    lower, upper = np.quantile(y, [0.005, 0.995])
    return np.asarray(np.clip(y, lower, upper))


@dataclass
class LightGbmHead:
    settings: LightGbmSettings
    seed: int
    threads: int
    booster: Any = None

    def fit(self, x: pd.DataFrame, y: np.ndarray, head: Head) -> Self:
        regression = head is Head.EXPECTED_RETURN
        s = self.settings
        params = {
            "objective": "regression" if regression else "binary",
            "learning_rate": s.learning_rate,
            "num_leaves": s.num_leaves,
            "min_data_in_leaf": s.min_data_in_leaf,
            "feature_fraction": s.feature_fraction,
            "bagging_fraction": s.bagging_fraction,
            "bagging_freq": 1,
            "lambda_l2": s.lambda_l2,
            "seed": self.seed,
            "deterministic": True,
            "force_row_wise": True,
            "num_threads": self.threads,
            "verbosity": -1,
        }
        target = _clip_tails(y) if regression else y
        self.booster = lgb.train(params, lgb.Dataset(x, target), num_boost_round=s.trees)
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.booster.predict(x, num_threads=self.threads), dtype="float64")

    def contributions(self, x: pd.DataFrame) -> np.ndarray:
        """How far each feature moved the raw score of each row (SHAP values)."""
        found = self.booster.predict(x, num_threads=self.threads, pred_contrib=True)
        return np.asarray(found, dtype="float64")[:, :-1]  # the last column is the average

    def dump(self) -> str:
        # The thread count does not change the model, so keep it out of the saved text.
        lines = self.booster.model_to_string().splitlines(keepends=True)
        return "".join(x for x in lines if not x.startswith("[num_threads:"))

    @classmethod
    def restore(cls, text: str, threads: int = 1) -> Self:
        return cls(LightGbmSettings(), 0, threads, lgb.Booster(model_str=text))


@dataclass
class BaseRateHead:
    """Always answers with the historical average. The most honest simple forecast."""

    value: float = 0.0

    def fit(self, x: pd.DataFrame, y: np.ndarray, head: Head) -> Self:
        self.value = float(np.mean(_clip_tails(y) if head is Head.EXPECTED_RETURN else y))
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return np.full(len(x), self.value)


@dataclass
class LinearHead:
    """Ridge or logistic regression on a few well-known momentum and volatility features."""

    state: dict[str, Any] = field(default_factory=dict)

    def _matrix(self, x: pd.DataFrame) -> np.ndarray:
        raw = x[list(_FEW)].to_numpy(dtype="float64")
        filled = np.where(np.isnan(raw), self.state["middle"], raw)
        scaled = (filled - self.state["middle"]) / self.state["scale"]
        return np.asarray(np.clip(scaled, -5, 5))

    def fit(self, x: pd.DataFrame, y: np.ndarray, head: Head) -> Self:
        raw = x[list(_FEW)].to_numpy(dtype="float64")
        self.state = {
            "middle": np.nanmedian(raw, axis=0),
            "scale": np.nanstd(raw, axis=0) + 1e-9,
            "logistic": head is not Head.EXPECTED_RETURN,
        }
        z = self._matrix(x)
        if not self.state["logistic"]:
            model = Ridge(alpha=100.0).fit(z, _clip_tails(y))
            self.state |= {"coef": model.coef_, "intercept": float(model.intercept_)}
        elif y.min() == y.max():
            edge = np.clip(y[0], _CLIP, 1 - _CLIP)
            self.state |= {"coef": np.zeros(z.shape[1]), "intercept": float(_logit(edge))}
        else:
            model = LogisticRegression(alpha=10.0, max_iter=500).fit(z, y)
            self.state |= {"coef": model.coef_[0], "intercept": float(model.intercept_[0])}
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        value = self._matrix(x) @ self.state["coef"] + self.state["intercept"]
        return np.asarray(_sigmoid(value) if self.state["logistic"] else value)


def _logit(p: Any) -> Any:
    clipped = np.clip(p, _CLIP, 1 - _CLIP)
    return np.log(clipped / (1 - clipped))


def _sigmoid(z: Any) -> Any:
    return 1 / (1 + np.exp(-z))


def _level_blocks(raw: np.ndarray, block: np.ndarray, head: Head) -> np.ndarray:
    """Give every held-out block the same average raw prediction.

    Each block is predicted by a model that did not see it, so a block with a high base rate gets
    low predictions and the other way round. Pooled as they are, that hides a real signal. This
    keeps the order inside each block and drops the differences between blocks.
    """
    logit = head is not Head.EXPECTED_RETURN
    value = _logit(raw) if logit else raw
    level = value - pd.Series(value).groupby(block).transform("mean").to_numpy() + value.mean()
    return np.asarray(_sigmoid(level) if logit else level)


@dataclass(frozen=True)
class Calibrator:
    """Maps raw head output to an honest number.

    sigmoid: Platt scaling with two parameters; safe on small, overlapping samples.
    isotonic: any rising curve; needs a lot of data. Small samples get sigmoid instead.
    shrink: pulls expected returns toward the average by a factor learned out of fold.
    """

    kind: str
    x: tuple[float, ...]
    y: tuple[float, ...]

    @classmethod
    def fit(cls, raw: np.ndarray, y: np.ndarray, head: Head, method: str) -> Calibrator:
        if head is Head.EXPECTED_RETURN:
            target = _clip_tails(y)
            center = float(raw.mean())
            spread = float(((raw - center) ** 2).mean())
            slope = float(((raw - center) * target).mean()) / spread if spread > 1e-16 else 0.0
            return cls("shrink", (center, min(max(slope, 0.0), 1.0)), (float(target.mean()),))
        if y.min() == y.max() or float(np.std(raw)) < 1e-9:
            return cls("sigmoid", (0.0, float(_logit(y.mean()))), ())
        if method == "isotonic" and len(y) >= MIN_ISOTONIC_ROWS:
            curve = IsotonicRegression(y_min=_CLIP, y_max=1 - _CLIP, out_of_bounds="clip")
            curve.fit(raw, y)
            points = (curve.X_thresholds_, curve.y_thresholds_)
            return cls("isotonic", *(tuple(float(v) for v in p) for p in points))
        fitted = LogisticRegression(alpha=1e-6, max_iter=500).fit(_logit(raw)[:, None], y)
        slope = max(float(fitted.coef_[0][0]), 0.0)
        if slope == 0.0:
            return cls("sigmoid", (0.0, float(_logit(y.mean()))), ())
        return cls("sigmoid", (slope, float(fitted.intercept_[0])), ())

    def apply(self, raw: np.ndarray) -> np.ndarray:
        if self.kind == "shrink":
            center, slope = self.x
            return np.asarray(self.y[0] + slope * (raw - center))
        if self.kind == "isotonic":
            return np.asarray(np.interp(raw, self.x, self.y))
        slope, intercept = self.x
        return np.asarray(_sigmoid(slope * _logit(raw) + intercept))


@dataclass(frozen=True)
class SeenInputs:
    """What each feature looked like in training. A model knows nothing about other inputs."""

    lowest: dict[str, float]
    highest: dict[str, float]
    always: tuple[str, ...]
    """The features that were almost never missing."""

    @classmethod
    def of(cls, x: pd.DataFrame) -> SeenInputs:
        known = x.loc[:, x.notna().any()]
        missing = x.isna().mean()
        return cls(
            lowest={str(k): float(v) for k, v in known.min().items()},
            highest={str(k): float(v) for k, v in known.max().items()},
            always=tuple(str(k) for k in x.columns[missing < _RARELY_MISSING]),
        )

    def unusual(self, x: pd.DataFrame) -> list[tuple[str, ...]]:
        """For each row, the features far outside the training values, or missing unlike there."""
        names = list(self.lowest)
        lowest, highest = pd.Series(self.lowest), pd.Series(self.highest)
        room = _ROOM * (highest - lowest) + 1e-9
        values = x[names]
        odd = (values < lowest - room) | (values > highest + room)
        for name in self.always:
            odd[name] |= x[name].isna()
        return [
            tuple(name for name, is_odd in zip(names, row, strict=True) if is_odd)
            for row in odd.to_numpy()
        ]


@dataclass
class ForecastModel:
    """Four calibrated heads that are trained and saved together."""

    heads: dict[Head, HeadModel]
    calibrators: dict[Head, Calibrator]
    features: tuple[str, ...]
    seen: SeenInputs

    def predict(self, x: pd.DataFrame) -> Predictions:
        ordered = x.loc[:, list(self.features)]
        return {
            head: self.calibrators[head].apply(model.predict(ordered))
            if head in self.calibrators
            else model.predict(ordered)
            for head, model in self.heads.items()
        }

    def top_features(self, x: pd.DataFrame, count: int = 3) -> list[tuple[FeatureWeight, ...]]:
        """For each row, the features that moved the chance of a gain most.

        Empty when calibration found no signal, because then every stock gets the same chance.
        """
        flat = self.calibrators.get(Head.PROB_POSITIVE)
        if flat is not None and flat.kind == "sigmoid" and flat.x[0] == 0:
            return [()] * len(x)
        booster = cast(LightGbmHead, self.heads[Head.PROB_POSITIVE])
        moved = booster.contributions(x.loc[:, list(self.features)])
        best = np.argsort(-np.abs(moved), axis=1, kind="stable")[:, :count]
        return [
            tuple(FeatureWeight(name=self.features[i], weight=float(row[i])) for i in top if row[i])
            for row, top in zip(moved, best, strict=True)
        ]

    def artifacts(self) -> dict[str, bytes]:
        """Files to save. Only the LightGBM model is ever saved, never a baseline."""
        files = {
            f"{head.value}.txt": cast(LightGbmHead, model).dump().encode()
            for head, model in self.heads.items()
        }
        meta = {
            "features": list(self.features),
            "seen": asdict(self.seen),
            "calibrators": {
                head.value: {"kind": c.kind, "x": list(c.x), "y": list(c.y)}
                for head, c in self.calibrators.items()
            },
        }
        files["model.json"] = json.dumps(meta, sort_keys=True).encode()
        return files

    @classmethod
    def from_artifacts(cls, files: dict[str, bytes], threads: int = 1) -> ForecastModel:
        meta = json.loads(files["model.json"])
        return cls(
            heads={
                h: LightGbmHead.restore(files[f"{h.value}.txt"].decode(), threads) for h in Head
            },
            calibrators={
                Head(name): Calibrator(c["kind"], tuple(c["x"]), tuple(c["y"]))
                for name, c in meta["calibrators"].items()
            },
            features=tuple(meta["features"]),
            seen=SeenInputs(
                meta["seen"]["lowest"], meta["seen"]["highest"], tuple(meta["seen"]["always"])
            ),
        )


def fit_model(
    make_head: Any,
    x: pd.DataFrame,
    labels: pd.DataFrame,
    session: np.ndarray,
    calendar: np.ndarray,
    *,
    calibration_blocks: int,
    embargo: int,
    method: str,
) -> ForecastModel:
    """Fit every head on all rows, and its calibrator on purged out-of-fold predictions."""
    label_end = labels["label_end"].to_numpy()
    folds = (
        list(
            purged_blocks(session, label_end, calendar, blocks=calibration_blocks, embargo=embargo)
        )
        if calibration_blocks > 1
        else []
    )
    heads: dict[Head, HeadModel] = {}
    calibrators: dict[Head, Calibrator] = {}
    for head in Head:
        y = labels[LABEL_OF[head]].to_numpy(dtype="float64")
        heads[head] = make_head().fit(x, y, head)
        if folds:
            raw, block = np.full(len(y), np.nan), np.zeros(len(y), dtype=int)
            for number, fold in enumerate(folds):
                part = make_head().fit(x.iloc[fold.train], y[fold.train], head)
                raw[fold.test], block[fold.test] = part.predict(x.iloc[fold.test]), number
            done = np.isfinite(raw)
            if done.any():
                level = _level_blocks(raw[done], block[done], head)
                calibrators[head] = Calibrator.fit(level, y[done], head, method)
    return ForecastModel(heads, calibrators, tuple(x.columns), SeenInputs.of(x))


__all__ = [
    "PROBABILITY_HEADS",
    "BaseRateHead",
    "Calibrator",
    "ForecastModel",
    "LightGbmHead",
    "LightGbmSettings",
    "LinearHead",
    "SeenInputs",
    "fit_model",
]
