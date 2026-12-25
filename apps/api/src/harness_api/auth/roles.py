"""What a route asks of its caller. Every route names a role, and a test fails on one without."""

from __future__ import annotations

from dataclasses import dataclass

from harness.tools import Effect, Tool
from starlette.requests import HTTPConnection

from harness_api.context import Caller, Role, Step
from harness_api.http import ApiError
from harness_api.integrations.catalogue import catalogue

# The tools a viewer may run: they only look something up. Any other tool needs a trader, a new one
# too until it is added here. ``Effect.READ`` alone is not enough: ``run_backtest`` and
# ``get_factor_ic`` have it, yet they take a backtest worker, and the first one saves a run.
VIEWER_TOOLS = frozenset(
    {
        "list_instruments",
        "get_price_history",
        "get_market_overview",
        "get_market_regime",
        "get_quote",
        "get_live_analysis",
        "scan_live_analysis",
        "get_analysis_events",
        "get_company_announcements",
        "get_stock_timeline",
        "get_world_events",
        "get_world_market_data",
        "get_stock_news",
        "get_event_impacts",
        "get_research_report",
        "get_backtest",
        "list_research_runs",
        "plan_research",
        "get_paper_account",
        "get_paper_performance",
        "get_service_status",
        "list_alerts",
        "list_notifications",
        "get_stock_forecast",
        "get_broker_holdings",  # the caller's own brokers only
        "get_forecast_rankings",
        "get_daily_leads",
        "get_lead_record",
        "screen_stocks",
    }
)


# What a person's goal may use while nobody is there: the same, and two that only suggest. Those
# change nothing until the person presses the card in the report.
# A goal can't start research, so a plan is no use to it.
GOAL_TOOLS = (VIEWER_TOOLS - {"plan_research"}) | {"propose_alert", "propose_watchlist_change"}


_STEPS: dict[Step, str] = {
    "code": "Enter the code from your authenticator app first.",
    "change_password": "Choose a password of your own first.",  # pragma: allowlist secret
    "set_up_two_step": "Set up two-step sign-in first. This server asks for it.",
}


def role_for(tool: Tool | None) -> Role:
    """Who may run ``tool`` by name. A tool that isn't there needs a trader too."""
    if tool is not None and tool.effect is Effect.READ:
        added = (name for spec in catalogue().values() for name in spec.viewer_tools)
        if tool.name in VIEWER_TOOLS or tool.name in added:
            return Role.VIEWER
    return Role.TRADER


def refusal(who: Caller, tool: Tool) -> str | None:
    """Why ``who`` may not run ``tool`` in a chat turn or for a goal. None: they may."""
    if who.kind == "goal":
        if tool.effect is Effect.READ and tool.name in GOAL_TOOLS:
            return None
        return f"A goal only reads and suggests, so it can't use {tool.name}."
    if who.role is None or who.role.covers(role_for(tool)):
        return None
    return f"Your login can't do this. It needs {role_for(tool)} rights."


def caller_of(connection: HTTPConnection) -> Caller:
    """The caller that the middleware found. This refuses a request that somehow missed it."""
    who = connection.scope.get("state", {}).get("caller")
    if not isinstance(who, Caller):
        raise ApiError(401, "unauthorized", "Log in or send a valid token.")
    return who


# FastAPI runs a dependency that isn't ``async`` in a thread. These only look at the caller, so the
# way to the thread and back cost far more than they do.


async def asking(connection: HTTPConnection) -> Caller:
    """``caller_of``, for ``Depends``."""
    return caller_of(connection)


def check_role(who: Caller, needed: Role) -> None:
    if who.step is not None:
        raise ApiError(403, "step_required", _STEPS[who.step])
    if who.role is None or not who.role.covers(needed):
        raise ApiError(403, "forbidden", f"Your login can't do this. It needs {needed} rights.")


def check_fresh_login(who: Caller) -> None:
    if not who.is_person:
        raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")
    if not who.fresh:
        raise ApiError(
            403, "fresh_login_required", "Log in again first. This needs a recent login."
        )


async def require_person(connection: HTTPConnection) -> None:
    """Someone at the screen, about their own login. Also before the last step of a sign-in."""
    if not caller_of(connection).is_person:
        raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")


@dataclass(frozen=True, slots=True)
class RoleCheck:
    needed: Role

    async def __call__(self, connection: HTTPConnection) -> None:
        check_role(caller_of(connection), self.needed)


def require_role(needed: Role) -> RoleCheck:
    """``Depends(require_role(Role.TRADER))`` on a route or a WebSocket."""
    return RoleCheck(needed)


async def require_operator(connection: HTTPConnection) -> None:
    """Someone at the screen who runs the platform. A customer's admin never is one."""
    who = caller_of(connection)
    if not (who.operator and who.is_person):
        raise ApiError(403, "forbidden", "Only an operator of this server can do this.")


async def require_fresh_login(connection: HTTPConnection) -> None:
    """A person who signed in a few minutes ago (``FRESH_LOGIN_MINUTES``), at the screen now."""
    check_fresh_login(caller_of(connection))
