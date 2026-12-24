"""Who must use two-step sign-in: the server's rule, and each organisation's own beside it."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast, get_args

from sqlalchemy import select, update

from harness_api.audit import Audit
from harness_api.context import Caller, Role, TwoStepRule
from harness_api.db import OrganisationRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

_ORDER: tuple[str, ...] = get_args(TwoStepRule)


def stricter(one: str, other: str) -> TwoStepRule:
    return cast("TwoStepRule", max(one, other, key=_ORDER.index))


def asks(rule: TwoStepRule, role: Role) -> bool:
    return rule == "everyone" or (rule == "admins" and role is Role.ADMIN)


class CompanyRule:
    """The rule of the caller's organisation."""

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        *,
        server: TwoStepRule,
        on_change: Callable[[], None],
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self.server = server
        self._on_change = on_change

    async def now(self) -> TwoStepRule:
        ours = select(OrganisationRow.two_step_required).where(
            OrganisationRow.id == current_organisation()
        )
        async with self._sessions() as session:
            return cast("TwoStepRule", (await session.scalars(ours)).one())

    async def change(self, who: Caller, rule: TwoStepRule) -> TwoStepRule:
        """Only someone who has a second step can ask others for one, so an admin always gets in."""
        if stricter(rule, self.server) != rule:
            raise ApiError(
                409,
                "conflict",
                f"This server asks {_WHOM[self.server]} for two-step sign-in, and a company can't "
                "ask for less.",
            )
        ours = OrganisationRow.id == current_organisation()
        async with self._sessions.begin() as session:
            before = (
                await session.scalars(
                    select(OrganisationRow.two_step_required).where(ours).with_for_update()
                )
            ).one()
            if rule == before:
                return rule
            if stricter(rule, before) == rule:
                has_it = select(UserRow.id).where(
                    UserRow.id == who.user_id, UserRow.totp_enabled_at.is_not(None)
                )
                if await session.scalar(has_it) is None:
                    raise ApiError(
                        409,
                        "conflict",
                        "Set up two-step sign-in for your own account first. Then you can ask "
                        "others for it.",
                    )
            await self._audit.add(
                session,
                "company.two_step",
                before={"required": before},
                after={"required": rule},
            )
            await session.execute(
                update(OrganisationRow).where(ours).values(two_step_required=rule)
            )
        self._on_change()
        return rule


_WHOM: dict[TwoStepRule, str] = {
    "nobody": "nobody",
    "admins": "every admin",
    "everyone": "everyone",
}
