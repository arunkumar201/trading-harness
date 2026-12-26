"""A fingerprint of the code that handles orders, risk or the ledger.

The paper run starts its count again when this changes from one day to the next. It is a hash of
the source of each module below, as installed, so it needs no git and works in the image. Whatever
else changes (screens, chat, research, settings) leaves it as it was.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from importlib.util import find_spec
from pathlib import Path

# A name of a package stands for all the Python files in it. A new module that places, checks,
# fills or books orders belongs here.
MONEY_CODE = (
    "harness.abroad",
    "harness.calendar",
    "harness.calendar_files",
    "harness.charges",
    "harness.connectors",
    "harness.domain",
    "harness.events",
    "harness.exchange",
    "harness.execution",
    "harness.intraday",
    "harness.ledger",
    "harness.limit_use",
    "harness.markets",
    "harness.money",
    "harness.orders",
    "harness.paper",
    "harness.risk",
    "harness.us_charges",
    "harness_api.core",
    "harness_api.drafts",
    "harness_api.intraday",
    "harness_api.paper",
    "harness_api.us_shares",
    "harness_market.exchange_rates",
    "harness_market.reference",
    "harness_market.session",
    "harness_market.share_actions",
)


def fingerprint(modules: Iterable[str] = MONEY_CODE) -> dict[str, str]:
    """The hash of each module by its name. A module that is gone is an error, not a change."""
    found = {}
    for name in modules:
        spec = find_spec(name)
        if spec is None or spec.origin is None:
            raise RuntimeError(f"There is no module {name}. Put money_code.py right.")
        source = Path(spec.origin)
        package = source.name == "__init__.py"
        digest = hashlib.sha256()
        for file in sorted(source.parent.rglob("*.py")) if package else [source]:
            digest.update(file.relative_to(source.parent).as_posix().encode() + b"\0")
            digest.update(file.read_bytes() + b"\0")
        found[name] = digest.hexdigest()[:16]
    return found
