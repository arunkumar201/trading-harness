"""Groww, through its trade API. It has no demo account."""

from __future__ import annotations

from harness_api.integrations.broker import broker_spec

SPEC = broker_spec(
    "groww",
    "Groww",
    terms="Check its API terms before others use this app.",
    accounts="Real Groww accounts",
)
