"""What a message in the inbox is about, in the few groups that a person chooses between."""

# Joins fixed pieces of SQL only; every value is bound.

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Literal, get_args

from ..db import Row, marks

Subject = Literal["price", "news", "feed", "account", "forecast"]
SUBJECTS: tuple[Subject, ...] = get_args(Subject)
ALWAYS_SHOWN: frozenset[Subject] = frozenset({"account"})
"""Nobody can hide a warning about the account."""

_TRIGGERS: Mapping[str, Subject] = {
    "price_level": "price",
    "percent_move": "price",
    "volume_jump": "price",
    "indicator": "price",
    "event": "news",
    "stale_feed": "feed",
    "daily_loss": "account",
    "forecast_change": "forecast",
}
_KINDS: Mapping[str, Subject] = {"thesis": "forecast", "model": "forecast"}

# Of the message ``n``: the rule that fired. Its trigger says what the message is about.
_RULE = (
    " FROM alert_firings f JOIN alert_rules r ON r.rule_id=f.rule_id"
    " WHERE n.kind='alert' AND f.firing_id=n.ref_id"
)
RULE_OF_MESSAGE = f"(SELECT r.spec{_RULE}) AS rule_spec"


def subject_of(row: Row) -> Subject | None:
    """None for something newer than this list, which is always shown."""
    if row["rule_spec"] is not None:
        trigger = json.loads(row["rule_spec"]).get("trigger", {})
        return _TRIGGERS.get(trigger.get("kind", ""))
    return _KINDS.get(row["kind"])


def without(hidden: Collection[str]) -> tuple[str, tuple[str, ...]]:
    """SQL that leaves these out of the messages ``n``, and its values. It goes last in a query
    whose other places are plain question marks."""
    away = frozenset(hidden) - ALWAYS_SHOWN
    kinds = tuple(kind for kind, subject in _KINDS.items() if subject in away)
    # Inside a text of the rule a quote is escaped, so only the trigger's own kind matches.
    triggers = tuple(f'%"kind":"{kind}"%' for kind, subject in _TRIGGERS.items() if subject in away)
    sql = f" AND n.kind NOT IN ({marks(kinds)})" if kinds else ""
    if triggers:
        any_of = " OR ".join(["REPLACE(r.spec, '\": \"', '\":\"') LIKE ?"] * len(triggers))
        sql += f" AND NOT EXISTS (SELECT 1{_RULE} AND ({any_of}))"
    return sql, (*kinds, *triggers)
