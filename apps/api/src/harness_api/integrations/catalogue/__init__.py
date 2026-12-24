"""Finds every integration: each module in this folder has one ``SPEC``. No list to edit."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Mapping
from functools import cache

from harness_api.integrations.spec import AnySpec


@cache
def catalogue() -> Mapping[str, AnySpec]:
    """By id, in the order of their titles."""
    found: dict[str, AnySpec] = {}
    for module in pkgutil.iter_modules(__path__):
        spec: AnySpec = importlib.import_module(f"{__name__}.{module.name}").SPEC
        if spec.id != module.name:
            raise ValueError(f"The id in catalogue/{module.name}.py must be {module.name!r}")
        found[spec.id] = spec
    return dict(sorted(found.items(), key=lambda item: item[1].title.lower()))
