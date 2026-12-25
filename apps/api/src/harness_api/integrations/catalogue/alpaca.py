"""Alpaca, for US shares: its paper accounts and real ones."""

from __future__ import annotations

from harness_api.integrations.broker import broker_spec

SPEC = broker_spec(
    "alpaca",
    "Alpaca",
    terms="An app that others use needs Alpaca's approval.",
    accounts="Alpaca paper accounts and real ones",
)
