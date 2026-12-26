"""What each role may do, in words, for the screen that shows it.

The routes are what decides (``roles.RoleCheck``). A test fails when a line here says something else
than its routes do, and when a route that writes is on no line. What only an operator of the server
does is on none: it comes with no role.
"""

from __future__ import annotations

from collections.abc import Iterator

from harness_api.context import Role
from harness_api.permission import Permission as Permission

_V, _T, _A = Role.VIEWER, Role.TRADER, Role.ADMIN
PERMISSIONS: tuple[Permission, ...] = (
    Permission(
        "market.read",
        "Markets and research",
        "See prices, charts, news and forecasts",
        _V,
        (
            "GET /market/instruments",
            "GET /market/overview",
            "GET /market/regime",
            "GET /market/screener",
            "GET /market/bars/{symbol}",
            "GET /market/quotes",
            "GET /market/stream",
            "GET /market/announcements/{symbol}",
            "GET /market/timeline/{symbol}",
            "GET /data/status",
            "GET /data/backfills",
            "GET /intelligence/events",
            "GET /intelligence/impacts",
            "GET /forecasts/rankings",
            "GET /forecasts/stocks/{symbol}",
            "GET /forecasts/stocks/{symbol}/history",
            "GET /analysis/scan",
            "GET /analysis/stream",
            "GET /research/options",
            "GET /research/runs/{run_id}/events",
        ),
    ),
    Permission(
        "backtest.run",
        "Markets and research",
        "Run and stop backtests, research and lead rule tests, and manage alerts",
        _T,
        (
            "POST /research/backtests",
            "POST /research/backtests/{run_id}/cancel",
            "POST /leads/rule-tests",
        ),
    ),
    Permission(
        "lead_messages.change",
        "Markets and research",
        "Get the evening's stock leads by e-mail",
        _T,
        ("PUT /lead-messages",),
    ),
    Permission(
        "chat.use",
        "Markets and research",
        "Ask the assistant, add files to a question, and rename and delete your chats",
        _T,
        (
            "POST /chat",
            "PATCH /chat/conversations/{conversation_id}",
            "DELETE /chat/conversations/{conversation_id}",
            "POST /chat/attachments",
            "DELETE /chat/attachments/{attachment_id}",
        ),
    ),
    Permission(
        "assistant.manage",
        "Markets and research",
        "Set up the assistant for yourself: its instructions, tools, skills and memory",
        _T,
        (
            "PUT /assistant/settings",
            "PUT /assistant/tools/{name}",
            "POST /assistant/skills",
            "PUT /assistant/skills/{skill_id}",
            "DELETE /assistant/skills/{skill_id}",
            "POST /assistant/memory",
            "DELETE /assistant/memory/{fact_id}",
        ),
    ),
    Permission(
        "goal.manage",
        "Markets and research",
        "Give the assistant goals that it reports on by itself, and stop them",
        _T,
        (
            "POST /goals",
            "PUT /goals/{goal_id}",
            "PATCH /goals/{goal_id}",
            "DELETE /goals/{goal_id}",
            "POST /goals/{goal_id}/runs",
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
            "GET /paper/drafts",
        ),
    ),
    Permission(
        "order.place",
        "Paper trading",
        "Place, change and cancel paper orders",
        _T,
        (
            "POST /paper/orders",
            "PATCH /paper/orders/{order_id}",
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
        "account.reset",
        "Paper trading",
        "Reset the practice account with other starting cash",
        _A,
        ("POST /paper/reset",),
        recent_login=True,
    ),
    Permission(
        "broker.read",
        "Your brokers and assistants",
        "See and disconnect your own brokers, and let or stop your assistant reading",
        _V,
        (
            "GET /brokers",
            "GET /brokers/{broker}/portfolio",
            "DELETE /brokers/{broker}",
            "GET /mcp-keys",
            "DELETE /mcp-keys/{key_id}",
            "POST /mcp",
        ),
    ),
    Permission(
        "broker.connect",
        "Your brokers and assistants",
        "Connect a broker of your own, and make a key for your own assistant",
        _T,
        ("POST /brokers/{broker}/connect", "POST /mcp-keys"),
        recent_login=True,
    ),
    Permission(
        "broker.finish",
        "Your brokers and assistants",
        "Finish a broker login",
        _T,
        ("POST /brokers/{broker}/callback",),
    ),
    Permission(
        "layout.save",
        "Workspace",
        "Save and delete layouts",
        _T,
        ("POST /preferences/layouts", "DELETE /preferences/layouts"),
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
    Permission("users.read", "Administration", "See who has an account", _A, ("GET /users",)),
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
    Permission("ai.usage", "Administration", "See what the AI costs", _A, ("GET /admin/ai-usage",)),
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
        "See the company's country, home market, currency and time zone, and how it practises",
        _V,
        (
            "GET /company-settings",
            "GET /company-settings/paper-accounts",
            "GET /company-settings/us-shares",
        ),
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
        "paper_accounts.change",
        "Administration",
        "Give each trader a practice account of their own, and limit all of them together",
        _A,
        ("POST /company-settings/paper-accounts",),
        recent_login=True,
    ),
    Permission(
        "us_shares.change",
        "Administration",
        "Let the company practise with made-up US shares, or stop that",
        _A,
        ("POST /company-settings/us-shares",),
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


def all_permissions() -> Iterator[Permission]:
    """These, and what the integrations add."""
    from harness_api.integrations.catalogue import catalogue

    yield from PERMISSIONS
    for spec in catalogue().values():
        yield from spec.permissions
