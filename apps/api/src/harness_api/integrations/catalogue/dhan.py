"""Dhan, through DhanHQ: its sandbox and real accounts."""

from __future__ import annotations

from harness_api.integrations.broker import broker_spec

SPEC = broker_spec(
    "dhan",
    "Dhan",
    terms="Check its API terms before others use this app.",
    accounts="Dhan's sandbox and real Dhan accounts",
)
