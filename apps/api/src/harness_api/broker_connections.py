"""A person's own connection to their broker: connect, log in again each day, read, disconnect.

A connection belongs to one person, not to their organisation. Their keys and the broker's token are
kept encrypted and never leave the server. What the broker answers is read when asked and not
stored. Nothing here can place an order: that is ``broker_orders``, which no tool is given.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import structlog
from harness.brokers import Broker, Keys, Portfolio
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import SecretStr
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.alert_targets import Vault
from harness_api.audit import Audit
from harness_api.context import caller
from harness_api.db import BrokerConnectionRow, Sessions
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

log = structlog.get_logger("harness_api.brokers")

LOGIN_MINUTES = 10
_KEY_LENGTH = 4096
State = Literal["not_connected", "waiting", "connected", "login_needed"]
_NO_BROKER = "There is no broker by that name."
_LOGIN_OVER = "This login ran out or was used. Start again."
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
        switched_on: Callable[[str], bool] = lambda broker_id: False,
        can_order: Collection[str] = (),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``switched_on`` is asked about each broker outside this app; the practice ones are
        always there. ``can_order`` names those that the server's settings let orders go to."""
        self._sessions = sessions
        self._audit = audit
        self._brokers = {broker.id: broker for broker in brokers}
        self._key = key
        self._switched_on = switched_on
        self._can_order = can_order
        self._clock = clock

    async def view(self) -> dict[str, Any]:
        rows = await self._rows()
        return {"brokers": [self._shown(b, rows.get(b.id)) for b in self._offered()]}

    async def save_keys(self, broker_id: str, given: Mapping[str, SecretStr]) -> None:
        """Keep what the person copied from their broker, in place of what was there. It ends the
        login made with the keys before."""
        only_a_person()
        broker = self.broker(broker_id)
        wanted = {field.name for field in broker.keys}
        if not wanted:
            raise ApiError(409, "conflict", f"{broker.title} needs no keys.")
        values = {name: value.get_secret_value().strip() for name, value in given.items()}
        if values.keys() != wanted:
            names = ", ".join(sorted(wanted))
            raise ApiError(422, "invalid_request", f"{broker.title} needs exactly: {names}.")
        for field in broker.keys:
            value = values[field.name]
            if (
                not value
                or len(value) > _KEY_LENGTH
                or not (value.isascii() and value.isprintable())
            ):
                raise ApiError(
                    422, "invalid_request", f"Copy the {field.label} again. It isn't complete."
                )
        sealed = self._vault(broker).close(values, _keys_bound(broker_id))
        fresh = {
            "sealed_keys": sealed,
            "sealed": None,
            "account_label": None,
            "expires_at": None,
            "connected_at": None,
            "state_hash": None,
            "state_until": None,
        }
        async with self._sessions.begin() as session:
            await self._audit.add(session, "broker.keys", target=broker_id)
            row = await self._row(session, broker_id)
            token = None if row is None else self._token(broker, row)
            await self._put(session, broker_id, fresh)
        if token is not None:
            await self._log_out(broker, token)

    async def start(self, broker_id: str) -> dict[str, Any]:
        """Begin a login. An earlier connection stays until the new one is finished."""
        only_a_person()
        broker = self.broker(broker_id)
        self._vault(broker).require()
        keys = self._keys(broker, (await self._rows()).get(broker_id))
        state = secrets.token_urlsafe(32)
        pending = {
            "state_hash": _hash(state),
            "state_until": self._clock() + timedelta(minutes=LOGIN_MINUTES),
        }
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once.
            await self._audit.add(session, "broker.connect_start", target=broker_id)
            await self._put(session, broker_id, pending)
        return {"state": state, "login_url": broker.login_url(state, keys)}

    async def finish(self, broker_id: str, state: str, code: str) -> None:
        """The login came back. ``state`` works once, for the person who started it."""
        only_a_person()
        broker = self.broker(broker_id)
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
                .returning(BrokerConnectionRow)
            )
            row = used.scalar_one_or_none()
            if row is None:
                raise ApiError(409, "conflict", _LOGIN_OVER)
            keys, sealed_keys = self._keys(broker, row), row.sealed_keys
        login = await broker.exchange(code, keys)
        sealed = vault.close({"token": login.token.get_secret_value()}, _bound(broker_id))
        async with self._sessions.begin() as session:
            # Not which account: admins read the log, and a connection is its owner's alone.
            await self._audit.add(session, "broker.connect", target=broker_id)
            kept = await session.execute(
                update(BrokerConnectionRow)
                # Not when it was disconnected or got other keys meanwhile.
                .where(
                    *_mine(broker_id),
                    BrokerConnectionRow.sealed_keys.is_not_distinct_from(sealed_keys),
                )
                .values(
                    account_label=login.account_label[:64],
                    sealed=sealed,
                    expires_at=login.expires_at,
                    connected_at=self._clock(),
                )
                .returning(BrokerConnectionRow.broker)
            )
            if kept.first() is None:
                raise ApiError(409, "conflict", _LOGIN_OVER)

    async def disconnect(self, broker_id: str) -> None:
        """Forget the keys and the token. Also for a broker that was switched off, which then isn't
        told."""
        only_a_person()
        broker = self._any(broker_id)
        row = (await self._rows()).get(broker_id)
        if row is None:
            raise ApiError(404, "not_found", "That broker isn't connected.")
        token = self._token(broker, row)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "broker.disconnect", target=broker_id)
            await session.execute(delete(BrokerConnectionRow).where(*_mine(broker_id)))
        if token is not None and self._is_on(broker):
            await self._log_out(broker, token)

    async def _log_out(self, broker: Broker, token: str) -> None:
        try:
            await broker.logout(token)
        except Exception:  # ours is gone either way, and theirs ends by itself
            log.warning("broker_logout_failed", broker=broker.id)

    async def portfolio(self, broker_id: str) -> Portfolio:
        broker, token = await self.login(broker_id)
        return await broker.portfolio(token)

    async def login(self, broker_id: str) -> tuple[Broker, str]:
        """The caller's own broker and the token that works there now."""
        broker = self.broker(broker_id)
        return broker, self._working(broker, (await self._rows()).get(broker_id))

    async def portfolios(self) -> list[tuple[Broker, Portfolio | str]]:
        """Each connected broker with what is held there, or why it can't be read. All are asked at
        once, so the slowest one sets the time."""
        rows = await self._rows()

        async def read(broker: Broker) -> Portfolio | str:
            try:
                return await broker.portfolio(self._working(broker, rows[broker.id]))
            except (ApiError, ToolError) as error:  # such as today's login. Others don't need it
                return str(error)

        connected = [b for b in self._offered() if b.id in rows and rows[b.id].sealed]
        return list(zip(connected, await asyncio.gather(*map(read, connected)), strict=True))

    def _working(self, broker: Broker, row: BrokerConnectionRow | None) -> str:
        token = None if row is None else self._token(broker, row)
        if row is None or row.sealed is None:
            raise ApiError(409, "conflict", f"Connect {broker.title} first.")
        if token is None:
            raise ApiError(409, "conflict", f"Log in to {broker.title} again for today.")
        return token

    def _token(self, broker: Broker, row: BrokerConnectionRow) -> str | None:
        """None when there is none that works now."""
        if row.sealed is None or row.expires_at is None or row.expires_at <= self._clock():
            return None
        values = self._vault(broker).open(row.sealed, _bound(broker.id))
        return None if values is None else values["token"]

    def _opened_keys(self, broker: Broker, row: BrokerConnectionRow | None) -> Keys | None:
        if row is None or row.sealed_keys is None:
            return None
        return self._vault(broker).open(row.sealed_keys, _keys_bound(broker.id))

    def _keys(self, broker: Broker, row: BrokerConnectionRow | None) -> Keys:
        if not broker.keys:
            return {}
        if (keys := self._opened_keys(broker, row)) is None:
            raise ApiError(409, "conflict", f"Save your {broker.title} keys first.")
        return keys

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
            "demo": broker.demo,
            "can_order": broker.id in self._can_order,
            "keys": [field.model_dump() for field in broker.keys],
            "keys_saved": self._opened_keys(broker, row) is not None,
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

    def _is_on(self, broker: Broker) -> bool:
        return broker.sample or self._switched_on(broker.id)

    def _offered(self) -> list[Broker]:
        return [broker for broker in self._brokers.values() if self._is_on(broker)]

    def _any(self, broker_id: str) -> Broker:
        if (broker := self._brokers.get(broker_id)) is None:
            raise ApiError(404, "not_found", _NO_BROKER)
        return broker

    def broker(self, broker_id: str) -> Broker:
        """One that is switched on. Another isn't there, as far as anyone can tell."""
        if not self._is_on(broker := self._any(broker_id)):
            raise ApiError(404, "not_found", _NO_BROKER)
        return broker

    async def _row(self, session: AsyncSession, broker_id: str) -> BrokerConnectionRow | None:
        found: BrokerConnectionRow | None = await session.scalar(
            select(BrokerConnectionRow).where(*_mine(broker_id))
        )
        return found

    async def _put(self, session: AsyncSession, broker_id: str, values: dict[str, Any]) -> None:
        """Change the caller's row, or make it."""
        found = await session.execute(
            update(BrokerConnectionRow)
            .where(*_mine(broker_id))
            .values(**values)
            .returning(BrokerConnectionRow.broker)
        )
        if found.first() is None:
            await session.execute(
                insert(BrokerConnectionRow).values(
                    organisation_id=current_organisation(),
                    owner_id=caller().owner,
                    broker=broker_id,
                    **values,
                )
            )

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
        found = await self._connections.portfolios()
        if not found:
            raise ToolError("No broker is connected. Connect one under Account first.")
        accounts: list[dict[str, Any]] = []
        said: list[str] = []
        for broker, portfolio in found:
            if isinstance(portfolio, str):
                said.append(portfolio)
                continue
            accounts.append(
                {
                    "broker": broker.title,
                    "sample": broker.sample,
                    "demo": broker.demo,
                    **portfolio.model_dump(mode="json"),
                }
            )
            count = len(portfolio.holdings)
            made_up = ""
            if broker.sample:
                made_up = " (made-up practice data)"
            elif broker.demo:
                made_up = " (a demo account, no real money)"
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


def only_a_person() -> None:
    """A script, the chat and an assistant may read a connection. They can't make, end or trade on
    one."""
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


def _keys_bound(broker_id: str) -> str:
    """Not as the token's, so that one never opens in the place of the other."""
    return f"{_bound(broker_id)}:keys"


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()
