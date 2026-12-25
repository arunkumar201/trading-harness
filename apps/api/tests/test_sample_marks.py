"""Every answer built from sample prices says so.

A new endpoint or tool fails here until someone writes down which kind it is.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from api_support import Client, Connect, backtest_in, backtest_worker
from harness_api.analysis_stream import events
from lead_test_support import lead_test_in, lead_test_worker

SYMBOL = "ZELQORA"

# These show no price, so there is nothing to mark.
NO_PRICES = {
    "GET /healthz",
    "GET /readyz",
    "GET /api/v1/session",
    "POST /api/v1/session",
    "DELETE /api/v1/session",
    "GET /api/v1/services",
    "GET /api/v1/tools",
    "GET /api/v1/intelligence/events",  # marks its own headlines: test_sample_events.py
    "GET /api/v1/intelligence/impacts",  # marks its own headlines and stocks: test_api.py
    "DELETE /api/v1/paper/drafts/{draft_id}",
    "GET /api/v1/chat/conversations",
    "PATCH /api/v1/chat/conversations/{conversation_id}",
    "POST /api/v1/chat/attachments",
    "GET /api/v1/chat/attachments/{attachment_id}",
    "DELETE /api/v1/chat/attachments/{attachment_id}",
    "DELETE /api/v1/chat/conversations/{conversation_id}",
    "GET /api/v1/audit",  # who did what; a price in it is one a person typed, not a market price
    "GET /api/v1/users",
    "POST /api/v1/users",
    "PATCH /api/v1/users/{name}",
    "DELETE /api/v1/users/{name}",
    "POST /api/v1/session/code",
    "GET /api/v1/account",
    "POST /api/v1/account/password",
    "GET /api/v1/account/sessions",
    "DELETE /api/v1/account/sessions",
    "DELETE /api/v1/account/sessions/{session_id}",
    "POST /api/v1/account/two-step",
    "POST /api/v1/account/two-step/confirm",
    "DELETE /api/v1/account/two-step",
    "POST /api/v1/account/recovery-codes",
    "GET /api/v1/permissions",
    "GET /api/v1/assistant/settings",  # the person's own words and limits
    "PUT /api/v1/assistant/settings",
    "GET /api/v1/assistant/tools",  # names of tools
    "PUT /api/v1/assistant/tools/{name}",
    "GET /api/v1/assistant/skills",
    "POST /api/v1/assistant/skills",
    "PUT /api/v1/assistant/skills/{skill_id}",
    "DELETE /api/v1/assistant/skills/{skill_id}",
    "GET /api/v1/assistant/memory",
    "POST /api/v1/assistant/memory",
    "DELETE /api/v1/assistant/memory/{fact_id}",
    # Accounts, links, the plan and the organisations.
    "GET /api/v1/invitations",
    "POST /api/v1/invitations",
    "DELETE /api/v1/invitations/{invitation_id}",
    "POST /api/v1/users/{name}/link",
    "POST /api/v1/join",
    "POST /api/v1/join/look",
    "GET /api/v1/billing",
    "POST /api/v1/billing/plan",
    "GET /api/v1/platform/organisations",
    "POST /api/v1/platform/organisations",
    "PATCH /api/v1/platform/organisations/{slug}",
    "POST /api/v1/platform/organisations/{slug}/invitation",
    "GET /api/v1/platform/activity",
    "GET /api/v1/platform/organisations/{slug}/plan",
    "PUT /api/v1/platform/organisations/{slug}/plan",
    # The ways to sign in, and where alerts are sent.
    "GET /api/v1/session/ways",
    "POST /api/v1/session/forgot",
    "POST /api/v1/session/company",
    "POST /api/v1/session/company/finish",
    "GET /api/v1/company-sign-in",
    "POST /api/v1/company-sign-in",
    "DELETE /api/v1/company-sign-in",
    "GET /api/v1/alert-targets",
    "PUT /api/v1/alert-targets/email",
    "POST /api/v1/alert-targets/email/confirm",
    "PUT /api/v1/alert-targets/webhook",
    "PUT /api/v1/alert-targets/telegram",
    "PATCH /api/v1/alert-targets/{channel}",
    "DELETE /api/v1/alert-targets/{channel}",
    "POST /api/v1/alert-targets/{channel}/test",  # its words are its own, without a price
    # Each message says itself whether it is about sample prices: test_notifications.py and
    # test_webhooks.py
    "GET /api/v1/notifications",
    "GET /api/v1/notifications/stream",
    "POST /api/v1/notifications/read",
    "GET /api/v1/webhooks",
    "POST /api/v1/webhooks",
    "PATCH /api/v1/webhooks/{webhook_id}",
    "DELETE /api/v1/webhooks/{webhook_id}",
    "POST /api/v1/webhooks/{webhook_id}/key",
    "POST /api/v1/webhooks/{webhook_id}/test",
    "GET /api/v1/webhooks/{webhook_id}/deliveries",
    "POST /api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/again",
    "GET /api/v1/guide",
    "POST /api/v1/guide",
    "GET /api/v1/status",  # says itself that daily prices are the sample's: test_trust.py
    "POST /api/v1/account/close",
    "GET /api/v1/platform/health",
    "GET /api/v1/platform/jobs",
    "POST /api/v1/platform/jobs/{key}/retry",
    "POST /api/v1/platform/jobs/{key}/cancel",
    "GET /api/v1/platform/events",
    "GET /api/v1/platform/backups",
    "GET /api/v1/integrations",
    "GET /api/v1/integrations/summary",
    "PATCH /api/v1/integrations/{id}",
    "POST /api/v1/integrations/{id}/test",
    "DELETE /api/v1/users/{name}/sessions",
    "DELETE /api/v1/users/{name}/two-step",
    "GET /api/v1/preferences/layouts",  # panels and chart settings, never a stock
    "POST /api/v1/preferences/layouts",
    "DELETE /api/v1/preferences/layouts",
    "GET /api/v1/preferences/watchlist",  # names of stocks, without a price
    "POST /api/v1/preferences/watchlist",
    "GET /api/v1/preferences/workspace",  # an arrangement, names of stocks and saved filters
    "POST /api/v1/preferences/workspace",
    "POST /api/v1/research/backtests/{run_id}/cancel",  # a run that ends has no report
    "GET /api/v1/data/backfills",  # days that are loaded, and no price of them
    "POST /api/v1/data/backfills",
    "POST /api/v1/data/backfills/{id}/cancel",
    "GET /api/v1/macro/series",  # real ones or none: the server has no sample of them
    "GET /api/v1/macro/series/{id}",
    "GET /api/v1/research/options",  # what a run costs, and no price
    "GET /api/v1/research/runs/{run_id}/events",  # which step it is at
    "GET /api/v1/admin/ai-usage",
    "GET /api/v1/factors",
    # The report of a factor run says so itself: test_vibe_factors.py
    "GET /api/v1/factor-runs",
    "POST /api/v1/factor-runs",
    "GET /api/v1/factor-runs/{run_id}",
    "POST /api/v1/factor-runs/{run_id}/cancel",
    # Scores of models, each with ``is_sample``: test_training.py and test_experiments.py
    "GET /api/v1/admin/models",
    "GET /api/v1/admin/models/{model_id}",
    "POST /api/v1/admin/models/trainings",
    "POST /api/v1/admin/models/trainings/{training_id}/cancel",
    "POST /api/v1/admin/models/{model_id}/stage",
    "GET /api/v1/admin/experiments",
    "GET /api/v1/admin/experiments/{run_id}",
    "GET /api/v1/brokers",  # says of each broker whether it is a sample: test_brokers.py
    "POST /api/v1/brokers/{broker}/connect",
    "POST /api/v1/brokers/{broker}/callback",
    "DELETE /api/v1/brokers/{broker}",
    "GET /api/v1/brokers/{broker}/portfolio",
    "GET /api/v1/mcp-keys",
    "POST /api/v1/mcp-keys",
    "DELETE /api/v1/mcp-keys/{key_id}",
    "GET /api/v1/goals",
    "POST /api/v1/goals",
    "PUT /api/v1/goals/{goal_id}",
    "PATCH /api/v1/goals/{goal_id}",
    "DELETE /api/v1/goals/{goal_id}",
    "POST /api/v1/goals/{goal_id}/runs",
    "GET /api/v1/goals/{goal_id}/runs",
    "GET /api/v1/lead-messages",  # what the mail itself says: test_lead_messages.py
    "PUT /api/v1/lead-messages",
}
# ZIP files. An account made with sample prices says so in its id, a backtest and a forecast in a
# field, and the README explains it.
FILES = {"POST /api/v1/account/export", "POST /api/v1/admin/export"}
# Chat passes on tool results, and so does the report of a goal. Its own words are covered in
# test_chat.py and test_goals.py.
CHAT = {
    "POST /api/v1/chat",
    "GET /api/v1/chat/conversations/{conversation_id}",
    "GET /api/v1/goals/{goal_id}/runs/{run_id}",
}
# These need a live feed, which this app runs without. test_quotes.py checks that they are marked.
LIVE = {"GET /api/v1/market/quotes", "GET /api/v1/market/stream"}

# Those of an integration are there only while it is on, and it is off here.
NO_PRICE_TOOLS = {
    "load_skill",
    "propose_schedule",
    "propose_memory",
    "get_service_status",
    "plan_research",  # prices nothing; it names the researchers and the cost
    "start_research",
    "get_research_report",  # says so itself once there is a report: test_research_chat.py
    "list_research_runs",
    "cancel_research",
    # Each message of an alert is marked by itself: test_alerts.py
    "create_alert",
    "list_alerts",
    "set_alert_enabled",
    "delete_alert",
    "list_notifications",
    "mark_notifications_read",
    "list_audit_log",
    # The level is the person's own.
    "propose_alert",
    "propose_watchlist_change",
}
TOOLS: dict[str, dict[str, Any]] = {
    "list_instruments": {},
    "get_price_history": {"symbol": SYMBOL},
    "get_market_overview": {},
    "get_market_regime": {},
    "run_backtest": {},
    "replay_backtest": {},
    "start_backtest": {},
    "get_factor_ic": {"factor": "roc20"},
    "get_paper_account": {},
    "get_paper_performance": {},
    "draft_paper_order": {"symbol": SYMBOL, "side": "BUY", "quantity": 1},
    "get_quote": {"symbol": SYMBOL},
    "get_live_analysis": {"symbol": SYMBOL},
    "scan_live_analysis": {},
    "get_analysis_events": {},
    "get_stock_news": {"symbol": SYMBOL},
    "get_event_impacts": {},
    "get_company_announcements": {"symbol": SYMBOL},
    "get_stock_timeline": {"symbol": SYMBOL},
    "get_stock_forecast": {"symbol": SYMBOL},
    "get_forecast_rankings": {},
    "screen_stocks": {"presets": ["near_high"]},
    "get_daily_leads": {},
    "get_lead_record": {},
}


async def test_every_answer_with_sample_prices_says_so(client: Client) -> None:
    checked = set()

    async def ask(method: str, route: str, body: Any = None, **ids: str) -> Any:
        reply = await client.request(method, route.format(**ids), json=body)
        assert reply.status_code == 200, f"{method} {route}: {reply.text}"
        checked.add(f"{method} {route.partition('?')[0]}")
        return reply.json()

    paper = "/api/v1/paper"
    order = {"symbol": SYMBOL, "side": "BUY", "quantity": 1}
    found = {
        "instruments": (await ask("GET", "/api/v1/market/instruments"))["meta"],
        "overview": (await ask("GET", "/api/v1/market/overview"))["meta"],
        "regime": (await ask("GET", "/api/v1/market/regime"))["meta"],
        "screener": (await ask("GET", "/api/v1/market/screener"))["meta"],
        "bars": (await ask("GET", "/api/v1/market/bars/{symbol}", symbol=SYMBOL))["meta"],
        "all announcements": (await ask("GET", "/api/v1/market/announcements"))["meta"],
        "scan": await ask("GET", "/api/v1/analysis/scan"),
        "announcements": (await ask("GET", "/api/v1/market/announcements/{symbol}", symbol=SYMBOL))[
            "meta"
        ],
        "timeline": (await ask("GET", "/api/v1/market/timeline/{symbol}", symbol=SYMBOL))["meta"],
    }

    found["search"] = (await ask("GET", "/api/v1/market/search"))["directory"]
    found["listings"] = (await ask("GET", "/api/v1/market/listings?symbols=ZELQORA"))["directory"]
    (found["daily prices"],) = (await ask("GET", "/api/v1/data/status"))["sources"]
    found["leads"] = await ask("GET", "/api/v1/leads")
    found["ideas"] = await ask("GET", "/api/v1/ideas")
    found["lead record"] = await ask("GET", "/api/v1/leads/record")
    tests = "/api/v1/leads/rule-tests"
    started = (await client.post(tests, json={"rule": "breakout"})).json()
    async with lead_test_worker(client):
        await lead_test_in(client, started["id"], "done")
    found["rule test"] = await ask("POST", tests, {"rule": "breakout"})
    found["saved rule test"] = await ask("GET", tests + "/{test_id}", test_id=started["id"])
    found["rule test's report"] = found["saved rule test"]["report"]

    runs = "/api/v1/research/backtests"
    run = (await client.post(runs, json={})).json()
    async with backtest_worker(client):
        await backtest_in(client, run["id"], "done")
    found["backtest"] = (await ask("POST", runs, {}))["report"]["meta"]
    found["saved backtest"] = (await ask("GET", runs + "/{run_id}", run_id=run["id"]))["report"][
        "meta"
    ]
    (found["backtest list"],) = (await ask("GET", runs))["runs"]

    found["order"] = placed = await ask("POST", paper + "/orders", order)
    found["changed"] = await ask(
        "PATCH", paper + "/orders/{order_id}", {"quantity": 2}, order_id=placed["id"]
    )
    found["cancelled"] = await ask("DELETE", paper + "/orders/{order_id}", order_id=placed["id"])
    forecasts = "/api/v1/forecasts"
    found["ranked forecasts"] = await ask("GET", forecasts + "/rankings")
    found["forecasts"] = await ask("GET", forecasts + "/stocks/{symbol}", symbol=SYMBOL)
    found["forecast history"] = await ask(
        "GET", forecasts + "/stocks/{symbol}/history", symbol=SYMBOL
    )
    tool = "/api/v1/tools/{name}"
    draft = await ask("POST", tool, {"arguments": order}, name="draft_paper_order")
    draft_id = draft["data"]["draft"]["id"]
    seen = {"draft_hash": draft["data"]["draft"]["draft_hash"]}
    found["waiting drafts"] = await ask("GET", paper + "/drafts")
    confirm = paper + "/drafts/{draft_id}/confirm"
    found["confirmed"] = await ask("POST", confirm, seen, draft_id=draft_id)
    found["confirmed again"] = await ask("POST", confirm, seen, draft_id=draft_id)
    found["filled account"] = account = await client.next_session()
    assert account["positions"]
    found |= {f"order {o['id']} in the account": o for o in account["orders"]}
    found["account"] = await ask("GET", paper + "/account")
    changed = {"limits": found["account"]["limits"], "reason": "test"}
    found["limits"] = await ask("POST", paper + "/limits", changed)
    found["risk"] = await ask("GET", paper + "/risk")
    listed = (await ask("GET", paper + "/orders"))["orders"]
    assert listed
    found |= {f"order {o['id']} in the list": o for o in listed}
    found["performance"] = await ask("GET", paper + "/performance")
    tools = TOOLS | {"get_backtest": {"run_id": run["id"]}}
    for name, arguments in tools.items():
        found[f"tool {name}"] = await ask("POST", tool, {"arguments": arguments}, name=name)
    stop = {"engaged": True, "reason": "test"}
    found["kill switch"] = await ask("POST", paper + "/kill-switch", stop)
    state = {"state": "HALTED", "reason": "test"}
    found["trading state"] = await ask("POST", paper + "/trading-state", state)

    again = {"starting_cash": 500_000, "reason": "test"}
    found["reset"] = await ask("POST", paper + "/reset", again)

    refused = await client.post(paper + "/orders", json=order)
    found["refused order"] = refused.json()

    stream = events(client.services.analysis.updates([f"NSE:{SYMBOL}"]))
    first = (await anext(stream)).decode().split("data: ")[1]
    await stream.aclose()
    checked.add("GET /api/v1/analysis/stream")
    (found["analysis stream"],) = json.loads(first)["analyses"]

    unmarked = [name for name, part in found.items() if part.get("synthetic") is not True]
    assert unmarked == []

    app = client._transport.app  # type: ignore[attr-defined]
    routes = {
        f"{method.upper()} {path}"
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    known = checked | NO_PRICES | FILES | CHAT | LIVE
    assert routes == known, "say here whether a new endpoint shows prices"


async def test_every_tool_is_known_here(client: Client) -> None:
    tools = {t["name"] for t in (await client.get("/api/v1/tools")).json()["tools"]}
    # The first two need an id and are tested here. The last needs a broker: test_brokers.py
    others = {"cancel_paper_order", "get_backtest", "get_broker_holdings"}
    assert tools == TOOLS.keys() | NO_PRICE_TOOLS | others, "say here if a new tool shows prices"


async def test_cancelling_with_the_tool_is_marked(client: Client) -> None:
    order = {"symbol": SYMBOL, "side": "BUY", "quantity": 1}
    placed = (await client.post("/api/v1/paper/orders", json=order)).json()
    reply = await client.post(
        "/api/v1/tools/cancel_paper_order", json={"arguments": {"order_id": placed["id"]}}
    )
    assert reply.json()["synthetic"] is True


async def test_live_analysis_on_the_sample_feed_is_marked(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        stream = client.services.analysis.updates([f"NSE:{SYMBOL}"])
        async with asyncio.timeout(20):
            async for update in stream:
                assert all(view.synthetic for view in update.analyses)
                if any(view.status == "live" for view in update.analyses):
                    break
        await stream.aclose()
