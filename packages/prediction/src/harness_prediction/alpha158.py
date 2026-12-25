"""The copied Alpha158 set of ``vendor/vibe-factors`` behind the interface of ``features``.

A model gets them with ``TrainSettings(features="core+alpha158")``, and is approved only if it then
earns more than with our own features alone, see ``challengers``. Import this module only where the
``vibe-factors`` package is installed. The rest of this package does not need it.
"""

from __future__ import annotations

import importlib
import pkgutil
from functools import lru_cache, partial
from types import ModuleType

import pandas as pd
from vibe_factors.zoo import qlib158

from .features import FeatureInputs, FeatureSpec

PANEL = ("open", "high", "low", "close", "volume")


def _formula(x: FeatureInputs, module: ModuleType) -> pd.Series:
    """The copied code wants sessions down and stocks across."""
    return x.from_wide(module.compute({column: x.wide(column) for column in PANEL}))


@lru_cache(maxsize=1)
def alpha158() -> dict[str, FeatureSpec]:
    """Every copied feature by name, such as ``qlib158_roc20``.

    After a day without trades a feature stays not available until its whole window has trades.
    """
    specs = {}
    for found in pkgutil.iter_modules(qlib158.__path__):
        module = importlib.import_module(f"{qlib158.__name__}.{found.name}")
        meta = module.__alpha_meta__
        specs[meta["id"]] = FeatureSpec(
            name=meta["id"],
            version=1,
            lookback=meta["min_warmup_bars"],
            inputs=tuple(meta["columns_required"]),
            formula=partial(_formula, module=module),
        )
    return specs
