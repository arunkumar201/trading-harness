"""The checks that every broker connector must pass."""

from __future__ import annotations

from datetime import UTC, datetime

from harness.brokers import Broker, Keys, Portfolio

_WRITES = ("order", "place", "cancel", "modify", "trade", "buy", "sell", "transfer", "withdraw")


async def assert_broker_contract(broker: Broker, code: str, keys: Keys | None = None) -> Portfolio:
    """Log in with ``code``, read, and log out. Fails on a connector that looks able to write."""
    public = [name for name in dir(broker) if not name.startswith("_")]
    writes = [name for name in public if any(word in name.lower() for word in _WRITES)]
    assert not writes, f"{broker.id} must only read, but has {writes}"  # noqa: S101
    assert broker.id and broker.title and broker.notice and broker.markets  # noqa: S101
    assert {field.name for field in broker.keys} == set(keys or {}), "give each key it asks for"  # noqa: S101
    session = await broker.exchange(code, keys or {})
    token = session.token.get_secret_value()
    assert session.expires_at > datetime.now(UTC), "the login has already ended"  # noqa: S101
    assert token not in repr(session), "the token shows when the session is printed"  # noqa: S101
    portfolio = await broker.portfolio(token)
    held = {holding.currency for holding in [*portfolio.holdings, *portfolio.positions]}
    assert held <= set(broker.currencies), f"{broker.id} holds currencies it does not name"  # noqa: S101
    await broker.logout(token)
    return portfolio
