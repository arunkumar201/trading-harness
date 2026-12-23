"""The account lease: who may write an account, fenced by a number that only rises.

PostgreSQL's clock decides when a lease has expired, so the clocks of the processes don't matter.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.db import Sessions

_TAKE = text("""
    INSERT INTO account_leases AS l (account_id, holder, fencing_token, expires_at)
    VALUES (:account, :holder, 1, clock_timestamp() + make_interval(secs => :ttl))
    ON CONFLICT (account_id) DO UPDATE SET
        holder = excluded.holder,
        fencing_token = l.fencing_token + 1,
        expires_at = excluded.expires_at
    WHERE l.expires_at <= clock_timestamp()
    RETURNING fencing_token
""")
_MINE = "account_id = :account AND fencing_token = :token AND expires_at > clock_timestamp()"
_RENEW = text(f"""
    UPDATE account_leases SET expires_at = clock_timestamp() + make_interval(secs => :ttl)
    WHERE {_MINE} RETURNING fencing_token
""")  # noqa: S608 - only our own constant goes into the text
_FENCE = text(f"SELECT 1 FROM account_leases WHERE {_MINE} FOR UPDATE")  # noqa: S608 - as above
_RELEASE = text("""
    UPDATE account_leases SET expires_at = clock_timestamp()
    WHERE account_id = :account AND fencing_token = :token
""")


class LeaseLost(RuntimeError):
    """Another process may own the account now. This one must stop."""


class Lease:
    def __init__(
        self,
        sessions: Sessions,
        account_id: str,
        holder: str,
        ttl: float = 15.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sessions = sessions
        self.account_id = account_id
        self.holder = holder
        self.ttl = ttl
        self.renew_every = ttl / 3
        self.token: int | None = None
        self._clock = clock
        self._renewed = 0.0

    def holds(self) -> bool:
        """Whether to take orders. False once a renewal is missed, which is before the expiry."""
        return self.token is not None and self._clock() - self._renewed < 2 * self.renew_every

    async def try_take(self) -> bool:
        """Take the lease if nobody holds it. Each taking raises the fencing token by one."""
        asked = self._clock()  # before the call: the expiry is counted from no earlier than this
        async with self._sessions.begin() as session:
            token = await session.scalar(
                _TAKE, {"account": self.account_id, "holder": self.holder, "ttl": self.ttl}
            )
        if token is None:
            return False
        self.token, self._renewed = token, asked
        return True

    async def renew(self) -> None:
        asked = self._clock()
        async with self._sessions.begin() as session:
            kept = await session.scalar(_RENEW, self._mine() | {"ttl": self.ttl})
        if kept is None:
            self._lose()
        self._renewed = asked

    async def fence(self, session: AsyncSession) -> None:
        """Last step of a write transaction: refuse it unless the lease is still ours.

        The row stays locked until the commit, so nobody can take over in between. A process that
        stalls there has its transaction ended by PostgreSQL, so it can't commit late.
        """
        await session.execute(
            text("SELECT set_config('idle_in_transaction_session_timeout', :ms, true)"),
            {"ms": str(int(self.renew_every * 1000))},
        )
        if await session.scalar(_FENCE, self._mine()) is None:
            self._lose()

    async def release(self) -> None:
        """Let a successor start at once, after a clean stop."""
        if self.token is None:
            return
        async with self._sessions.begin() as session:
            await session.execute(_RELEASE, self._mine())
        self.token = None

    def _mine(self) -> dict[str, object]:
        return {"account": self.account_id, "token": self.token}

    def _lose(self) -> None:
        token, self.token = self.token, None
        raise LeaseLost(f"the lease on {self.account_id} with token {token} is no longer ours")
