"""A person's own connection to their broker: connect, log in again each day, read, disconnect.

A connection belongs to one person, not to their organisation. The broker's token is kept encrypted
and never leaves the server. What the broker answers is read when asked and not stored.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import structlog
from harness.brokers import Broker, Portfolio
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import SecretStr
from sqlalchemy import delete, insert, select, update

from harness_api.alert_targets import Vault
from harness_api.audit import Audit
from harness_api.context import caller
from harness_api.db import BrokerConnectionRow, Sessions
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

log = structlog.get_logger("harness_api.brokers")

LOGIN_MINUTES = 10
State = Literal["not_connected", "waiting", "connected", "login_needed"]
# A practice token opens nothing, so without a key of the server's own it may be sealed with this,
# and the app still starts with no keys. A real broker never gets this fallback.
_PRACTICE_KEY = SecretStr("the-practice-broker-keeps-no-secret")  # pragma: allowlist secret


class BrokerConnections:
    """All of it is about the caller."""

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        brokers: Iterable[Broker],
        key: SecretStr | None,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._brokers = {broker.id: broker for broker in brokers}
        self._key = key
        self._clock = clock

    async def view(self) -> dict[str, Any]:
        rows = await self._rows()
        return {"brokers": [self._shown(b, rows.get(b.id)) for b in self._brokers.values()]}

    async def start(self, broker_id: str) -> dict[str, Any]:
        """Begin a login. An earlier connection stays until the new one is finished."""
        _only_a_person()
        broker = self._broker(broker_id)
        self._vault(broker).require()
        state = secrets.token_urlsafe(32)
        pending = {
            "state_hash": _hash(state),
            "state_until": self._clock() + timedelta(minutes=LOGIN_MINUTES),
        }
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once.
            await self._audit.add(session, "broker.connect_start", target=broker_id)
            found = await session.execute(
                update(BrokerConnectionRow)
                .where(*_mine(broker_id))
                .values(**pending)
                .returning(BrokerConnectionRow.broker)
            )
            if found.first() is None:
                await session.execute(
                    insert(BrokerConnectionRow).values(
                        organisation_id=current_organisation(),
                        owner_id=caller().owner,
                        broker=broker_id,
                        **pending,
                    )
                )
        return {"state": state, "login_url": broker.login_url(state)}

    async def finish(self, broker_id: str, state: str, code: str) -> None:
        """The login came back. ``state`` works once, for the person who started it."""
        _only_a_person()
        broker = self._broker(broker_id)
        vault = self._vault(broker)
        async with self._sessions.begin() as session:
            used = await session.execute(
                update(BrokerConnectionRow)
                .where(
                    *_mine(broker_id),
                    BrokerConnectionRow.state_hash == _hash(state),
                    BrokerConnectionRow.state_until > self._clock(),
                )
                .values(state_hash=None, state_until=None)
                .returning(BrokerConnectionRow.broker)
            )
            if used.first() is None:
                raise ApiError(409, "conflict", "This login ran out or was used. Start again.")
        login = await broker.exchange(code)
        sealed = vault.close({"token": login.token.get_secret_value()}, _bound(broker_id))
        async with self._sessions.begin() as session:
            await self._audit.add(
                session,
                "broker.connect",
                target=broker_id,
                after={"account": login.account_label},
            )
            await session.execute(
                update(BrokerConnectionRow)
                .where(*_mine(broker_id))
                .values(
                    account_label=login.account_label,
                    sealed=sealed,
                    expires_at=login.expires_at,
                    connected_at=self._clock(),
                )
            )

    async def disconnect(self, broker_id: str) -> None:
        _only_a_person()
        broker = self._broker(broker_id)
        row = (await self._rows()).get(broker_id)
        if row is None:
            raise ApiError(404, "not_found", "That broker isn't connected.")
        token = self._token(broker, row)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "broker.disconnect", target=broker_id)
            await session.execute(delete(BrokerConnectionRow).where(*_mine(broker_id)))
        if token is not None:
            try:
                await broker.logout(token)
            except Exception:  # ours is gone either way, and theirs ends by the next morning
                log.warning("broker_logout_failed", broker=broker_id)

    async def portfolio(self, broker_id: str) -> Portfolio:
        broker = self._broker(broker_id)
        row = (await self._rows()).get(broker_id)
        token = None if row is None else self._token(broker, row)
        if row is None or row.sealed is None:
            raise ApiError(409, "conflict", f"Connect {broker.title} first.")
        if token is None:
            raise ApiError(409, "conflict", f"Log in to {broker.title} again for today.")
        return await broker.portfolio(token)

    async def connected(self) -> list[Broker]:
        """Those the caller has connected, whether or not today's login was done."""
        rows = await self._rows()
        return [b for b in self._brokers.values() if b.id in rows and rows[b.id].sealed]

    def _token(self, broker: Broker, row: BrokerConnectionRow) -> str | None:
        """None when there is none that works now."""
        if row.sealed is None or row.expires_at is None or row.expires_at <= self._clock():
            return None
        values = self._vault(broker).open(row.sealed, _bound(broker.id))
        return None if values is None else values["token"]

    def _shown(self, broker: Broker, row: BrokerConnectionRow | None) -> dict[str, Any]:
        state: State = "not_connected"
        if row is not None and row.sealed is not None:
            state = "connected" if self._token(broker, row) is not None else "login_needed"
        elif row is not None and row.state_until is not None and row.state_until > self._clock():
            state = "waiting"
        linked = row if row is not None and row.sealed is not None else None
        return {
            "id": broker.id,
            "title": broker.title,
            "sample": broker.sample,
            "markets": list(broker.markets),
            "currencies": list(broker.currencies),
            "notice": broker.notice,
            "state": state,
            "account_label": linked.account_label if linked else None,
            "connected_at": linked.connected_at if linked else None,
            "expires_at": linked.expires_at if linked else None,
        }

    def _vault(self, broker: Broker) -> Vault:
        key = self._key or (_PRACTICE_KEY if broker.sample else None)
        return Vault(key, "broker-tokens", "BROKER_TOKENS_SECRET")

    def _broker(self, broker_id: str) -> Broker:
        if (broker := self._brokers.get(broker_id)) is None:
            raise ApiError(404, "not_found", "There is no broker by that name.")
        return broker

    async def _rows(self) -> dict[str, BrokerConnectionRow]:
        async with self._sessions() as session:
            found = await session.scalars(
                select(BrokerConnectionRow).where(BrokerConnectionRow.owner_id == caller().owner)
            )
            return {row.broker: row for row in found}


class BrokerTools:
    """What the chat and a person's own assistant may ask about connected brokers: reading only."""

    name = "brokers"
    title = "Your brokers"

    def __init__(self, connections: BrokerConnections) -> None:
        self._connections = connections

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_broker_holdings",
                description="The holdings and cash in the person's own connected broker accounts, "
                "in any market: shares, funds and currency futures. Each amount is in the currency "
                "named beside it, so never add across currencies. These are not the paper account. "
                "It reads only.",
                input_model=ToolInput,
                handler=self._holdings,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        return Health.OK, "Reads the brokers that you connected. It can't place orders."

    async def _holdings(self, _: ToolInput) -> ToolResult:
        connected = await self._connections.connected()
        if not connected:
            raise ToolError("No broker is connected. Connect one under Account first.")
        accounts: list[dict[str, Any]] = []
        said: list[str] = []
        for broker in connected:
            try:
                portfolio = await self._connections.portfolio(broker.id)
            except ApiError as error:  # such as today's login, which another broker doesn't need
                said.append(error.message)
                continue
            accounts.append(
                {
                    "broker": broker.title,
                    "sample": broker.sample,
                    **portfolio.model_dump(mode="json"),
                }
            )
            count = len(portfolio.holdings)
            made_up = " (made-up practice data)" if broker.sample else ""
            said.append(f"{broker.title}: {count} holdings as of {portfolio.as_of}{made_up}.")
        if not accounts:
            raise ToolError(" ".join(said))
        return ToolResult(
            summary=" ".join(said),
            data={"accounts": accounts},
            source="Your connected brokers",
            as_of=max(account["as_of"] for account in accounts),
            synthetic=any(account["sample"] for account in accounts),
        )


def _only_a_person() -> None:
    """A script, the chat and an assistant may read a connection, never make or end one."""
    if not caller().is_person:
        raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")


def _mine(broker_id: str) -> tuple[Any, ...]:
    return (
        BrokerConnectionRow.owner_id == caller().owner,
        BrokerConnectionRow.broker == broker_id,
    )


def _bound(broker_id: str) -> str:
    """The token opens only in the row of this person and broker."""
    return f"{caller().owner}:{broker_id}"


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()
