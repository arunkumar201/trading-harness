"""The sets of features a model can be trained on, by the name in ``TrainSettings.features``."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Literal

import pandas as pd

from .data import MarketData
from .features import FEATURES, FeatureSpec, build_features, feature_fingerprint

FeatureSet = Literal["core", "core+alpha158"]
CORE: FeatureSet = "core"


def specs_of(name: FeatureSet) -> tuple[FeatureSpec, ...]:
    core = tuple(FEATURES.values())
    if name == CORE:
        return core
    from .alpha158 import alpha158  # needs the vibe-factors package, which the core set doesn't

    return (*core, *alpha158().values())


def builder_of(name: FeatureSet) -> Callable[[MarketData], pd.DataFrame]:
    return partial(build_features, specs=specs_of(name))


def fingerprint_of(name: FeatureSet) -> str:
    """Changes with the code behind any feature of the set, the copied formulas included."""
    if name == CORE:
        return feature_fingerprint()
    from vibe_factors.zoo import qlib158

    from . import alpha158

    digest = hashlib.sha256(f"{name}|{feature_fingerprint()}".encode())
    folder = Path(qlib158.__path__[0])
    shared = sorted(folder.parent.parent.glob("*.py"))
    for path in (Path(alpha158.__file__), *shared, *sorted(folder.glob("*.py"))):
        digest.update(f"|{path.name}|".encode() + path.read_bytes())
    return digest.hexdigest()


__all__ = ["CORE", "FeatureSet", "builder_of", "fingerprint_of", "specs_of"]
