"""Upstox, through its developer API."""

from __future__ import annotations

from harness_api.integrations.broker import broker_spec

SPEC = broker_spec(
    "upstox",
    "Upstox",
    terms="Check its API terms before others use this app.",
    accounts="Real Upstox accounts",
)
