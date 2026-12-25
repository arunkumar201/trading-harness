"""Zerodha, through Kite Connect. It has no demo account."""

from __future__ import annotations

from harness_api.integrations.broker import broker_spec

SPEC = broker_spec(
    "zerodha",
    "Zerodha",
    terms="An app that others use needs Zerodha's written permission.",
    accounts="Real Zerodha accounts",
)
