"""What each role may do, in words, for the screen that shows it.

The routes are what decides (``roles.RoleCheck``). A test fails when a line here says something else
than its routes do, and when a route that writes is on no line.
"""

from __future__ import annotations

from dataclasses import dataclass

from harness_api.context import Role


@dataclass(frozen=True, slots=True)
class Permission:
    key: str
    area: str
    label: str
    needs: Role
    routes: tuple[str, ...]
    recent_login: bool = False


_V, _T, _A = Role.VIEWER, Role.TRADER, Role.ADMIN
PERMISSIONS: tuple[Permission, ...] = (
    Permission(
        "market.read",
        "Markets and research",
        "See prices, charts, news and forecasts",
        _V,
        (
            "GET /market/instruments",
            "GET /market/indices",
            "GET /market/overview",
            "GET /market/regime",
            "GET /market/screener",
            "GET /market/bars/{symbol}",
            "GET /market/quotes",
            "GET /market/stream",
            "GET /market/announcements/{symbol}",
            "GET /market/company-accounts/{symbol}",
            "GET /intelligence/events",
            "GET /intelligence/impacts",
            "GET /forecasts/rankings",
            "GET /forecasts/stocks/{symbol}",
            "GET /forecasts/stocks/{symbol}/history",
            "GET /analysis/stream",
        ),
    ),
    Permission(
        "backtest.run",
        "Markets and research",
        "Run and stop backtests and research, and manage alerts",
        _T,
        (
            "POST /research/backtests",
            "POST /research/backtests/{run_id}/cancel",
        ),
    ),
    Permission(
        "chat.use",
        "Markets and research",
        "Ask the assistant, and rename and delete your chats",
        _T,
        (
            "POST /chat",
            "PATCH /chat/conversations/{conversation_id}",
            "DELETE /chat/conversations/{conversation_id}",
        ),
    ),
    Permission(
        "account.read",
        "Paper trading",
        "See the paper account, its orders, performance and risk",
        _V,
        (
            "GET /paper/account",
            "GET /paper/risk",
            "GET /paper/performance",
            "GET /paper/orders",
        ),
    ),
    Permission(
        "order.place",
        "Paper trading",
        "Place and cancel paper orders",
        _T,
        (
            "POST /paper/orders",
            "DELETE /paper/orders/{order_id}",
            "POST /paper/drafts/{draft_id}/confirm",
            "DELETE /paper/drafts/{draft_id}",
        ),
    ),
    Permission(
        "trading.stop",
        "Paper trading",
        "Stop all trading",
        _T,
        ("POST /paper/kill-switch", "POST /paper/trading-state"),
    ),
    # The two routes above take both. ``paper.set_trading_state`` asks for an admin on the way back.
    Permission("trading.start", "Paper trading", "Allow trading again", _A, (), recent_login=True),
    Permission(
        "limits.change",
        "Paper trading",
        "Change the risk limits",
        _A,
        ("POST /paper/limits",),
        recent_login=True,
    ),
    Permission(
        "layout.save",
        "Workspace",
        "Save and delete layouts",
        _T,
        ("POST /preferences/layouts", "DELETE /preferences/layouts"),
    ),
    Permission(
        "layout.share",
        "Workspace",
        "Share a layout with the company, and stop sharing it. An admin can remove anyone's",
        _T,
        ("POST /preferences/layouts/shared", "DELETE /preferences/layouts/shared/{shared_id}"),
    ),
    Permission(
        "layout.start",
        "Workspace",
        "Choose the shared layout that new people start with",
        _A,
        ("PUT /preferences/layouts/start",),
    ),
    Permission(
        "watchlist.save",
        "Workspace",
        "Keep watchlists and a workspace of their own, and close the guide to the first steps",
        _V,
        ("POST /preferences/watchlist", "POST /preferences/workspace", "POST /guide"),
    ),
    Permission("status.read", "Workspace", "See the status page", _V, ("GET /status",)),
    Permission("audit.read", "Administration", "Read the audit log", _V, ("GET /audit",)),
    Permission(
        "users.read",
        "Administration",
        "See who has an account, and who must use two-step sign-in",
        _A,
        ("GET /users", "GET /two-step-rule"),
    ),
    Permission(
        "users.manage",
        "Administration",
        "Add, change, turn off and remove users",
        _A,
        (
            "POST /users",
            "PATCH /users/{name}",
            "DELETE /users/{name}",
            "DELETE /users/{name}/sessions",
            "DELETE /users/{name}/two-step",
        ),
        recent_login=True,
    ),
    Permission(
        "two_step.require",
        "Administration",
        "Choose who must use two-step sign-in",
        _A,
        ("PUT /two-step-rule",),
        recent_login=True,
    ),
    Permission(
        "data.export",
        "Administration",
        "Download the data that the workspace shares",
        _A,
        ("POST /admin/export",),
        recent_login=True,
    ),
    Permission(
        "users.invite",
        "Administration",
        "Make and withdraw links to join, or to choose a new password",
        _A,
        (
            "POST /invitations",
            "DELETE /invitations/{invitation_id}",
            "POST /users/{name}/link",
        ),
        recent_login=True,
    ),
    Permission(
        "invitations.read",
        "Administration",
        "See which links still work",
        _A,
        ("GET /invitations",),
    ),
    Permission(
        "company_settings.read",
        "Administration",
        "See the company's country, home market, currency and time zone",
        _V,
        ("GET /company-settings",),
    ),
    Permission(
        "company_settings.change",
        "Administration",
        "Change the company's country, home market, currency and time zone",
        _A,
        ("POST /company-settings",),
        recent_login=True,
    ),
    Permission(
        "company.read",
        "Administration",
        "See how your company's own sign-in is set up",
        _A,
        ("GET /company-sign-in",),
    ),
    Permission(
        "company.change",
        "Administration",
        "Set up or remove your company's own sign-in",
        _A,
        ("POST /company-sign-in", "DELETE /company-sign-in"),
        recent_login=True,
    ),
    Permission(
        "alert_targets.read",
        "Administration",
        "See where alerts are sent besides the inbox",
        _A,
        ("GET /alert-targets",),
    ),
    Permission(
        "alert_targets.change",
        "Administration",
        "Choose where alerts are sent, and try it",
        _A,
        (
            "PUT /alert-targets/email",
            "POST /alert-targets/email/confirm",
            "PUT /alert-targets/webhook",
            "PUT /alert-targets/telegram",
            "PATCH /alert-targets/{channel}",
            "DELETE /alert-targets/{channel}",
            "POST /alert-targets/{channel}/test",
        ),
        recent_login=True,
    ),
    Permission(
        "billing.read",
        "Administration",
        "See the plan and what is used of it",
        _A,
        ("GET /billing",),
    ),
    Permission(
        "billing.change",
        "Administration",
        "Choose another plan",
        _A,
        ("POST /billing/plan",),
        recent_login=True,
    ),
)
