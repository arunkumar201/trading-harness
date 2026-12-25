from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from api_support import Client, Connect, FakeWorldMonitor, backtest_in, backtest_worker
from fastapi.routing import iter_route_contexts
from harness.market import BhavcopyProvider
from harness_api.app import create_app
from harness_api.integrations.routes import added_routes
from harness_api.settings import Settings

ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}


async def test_health(client: Client) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    assert (await client.get("/readyz")).json() == {
        "status": "ok",
        "checks": {"database": "ok", "redis": "not_configured", "books": "ok", "accounts": "ok"},
        "detail": None,
    }


async def test_ready_without_redis_is_degraded(connect: Connect) -> None:
    async with connect(redis_url="redis://127.0.0.1:1/0") as client:
        reply = await client.get("/readyz")
        assert reply.status_code == 200
        assert reply.json()["status"] == "degraded"
        assert reply.json()["checks"]["redis"] == "down"
        assert (await client.get("/api/v1/market/overview")).status_code == 200


async def test_services_and_tools(client: Client) -> None:
    body = (await client.get("/api/v1/services")).json()
    assert body["chat"] == {"mode": "commands", "model": None}
    assert body["live_trading"] is False
    assert body["trading"] == {"state": "ACTIVE", "reason": None, "books": "ok", "differences": []}
    by_name = {s["name"]: s for s in body["services"]}
    assert set(by_name) == {
        "market",
        "research",
        "paper",
        "worldmonitor",
        "announcements",
        "timeline",
        "analysis",
        "quotes",
        "analyst",
        "ai_research",
        "app",
        "monitoring",
        "forecasts",
        "models",
        "proposals",
        "screener",
        "leads",
        "brokers",
        "skills",
    }
    assert by_name["worldmonitor"]["health"] == "not_configured"
    assert "WORLDMONITOR_URL" in by_name["worldmonitor"]["setup"]  # this machine is the owner
    assert not re.search(r"`|[A-Z]+_[A-Z]+", " ".join(s["detail"] for s in body["services"]))

    tools = {t["name"]: t for t in (await client.get("/api/v1/tools")).json()["tools"]}
    assert set(tools) == {
        "list_instruments",
        "get_price_history",
        "get_market_overview",
        "get_market_regime",
        "run_backtest",
        "replay_backtest",
        "start_backtest",
        "get_backtest",
        "get_factor_ic",
        "get_paper_account",
        "get_paper_performance",
        "get_broker_holdings",
        "draft_paper_order",
        "cancel_paper_order",
        "plan_research",
        "start_research",
        "get_research_report",
        "list_research_runs",
        "cancel_research",
        "get_stock_news",
        "get_event_impacts",
        "get_company_announcements",
        "get_stock_timeline",
        "get_quote",
        "get_stock_forecast",
        "get_forecast_rankings",
        "get_service_status",
        "get_live_analysis",
        "scan_live_analysis",
        "get_analysis_events",
        "propose_alert",
        "propose_watchlist_change",
        "screen_stocks",
        "get_daily_leads",
        "get_lead_record",
        "load_skill",
        "propose_schedule",
        "propose_memory",
        "create_alert",
        "list_alerts",
        "set_alert_enabled",
        "delete_alert",
        "list_notifications",
        "mark_notifications_read",
        "list_audit_log",
    }
    assert tools["draft_paper_order"]["effect"] == "simulate"
    assert tools["draft_paper_order"]["connector"] == "paper"
    assert tools["get_price_history"]["input_schema"]["type"] == "object"


async def test_company_announcements(client: Client) -> None:
    path = "/api/v1/market/announcements/"
    body = (await client.get(path + "zelqora?limit=2")).json()
    assert body["symbol"] == "ZELQORA" and body["meta"]["synthetic"] is True
    newest, older = (a["date"] for a in body["announcements"])
    assert newest > older
    body = (await client.get(f"{path}ZELQORA?as_of={older}")).json()
    assert body["announcements"][0]["date"] == older
    assert (await client.get(path + "not%20one")).status_code == 404
    assert (await client.get(path + "ZELQORA?limit=51")).status_code == 422


async def test_announcements_of_several_companies(client: Client) -> None:
    path = "/api/v1/market/announcements"
    everyone = (await client.get(path)).json()
    found = everyone["announcements"]
    assert {a["symbol"] for a in found} == {"ZELQORA", "VAULTORA", "AUSHVERA"}
    assert [a["date"] for a in found] == sorted((a["date"] for a in found), reverse=True)
    assert everyone["more"] is False and everyone["meta"]["synthetic"] is True
    two = (await client.get(path, params={"symbols": "VAULTORA,AUSHVERA,NOSUCH"})).json()
    assert [a["symbol"] for a in two["announcements"]] == ["VAULTORA", "AUSHVERA"]
    first = (await client.get(path, params={"limit": 1})).json()
    assert first["announcements"] == found[:1] and first["more"] is True
    for wrong in ({"symbols": "not one"}, {"limit": 201}):
        assert (await client.get(path, params=wrong)).status_code == 422


async def test_run_tool(client: Client) -> None:
    reply = await client.post(
        "/api/v1/tools/get_price_history", json={"arguments": {"symbol": "ZELQORA"}}
    )
    assert reply.status_code == 200
    assert set(reply.json()) == {"summary", "data", "source", "as_of", "synthetic"}
    wrong = await client.post("/api/v1/tools/get_price_history", json={"arguments": {"sym": "X"}})
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (400, "tool_error")
    missing = await client.post("/api/v1/tools/launch", json={"arguments": {}})
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_found")


async def test_market(client: Client) -> None:
    listed = (await client.get("/api/v1/market/instruments")).json()
    assert {"symbol", "name", "sector", "exchange", "isin"} == set(listed["instruments"][0])
    assert listed["meta"]["synthetic"] is True

    overview = (await client.get("/api/v1/market/overview")).json()
    assert set(overview) == {"meta", "breadth", "sectors", "movers", "index"}
    assert len(overview["movers"]["gainers"][0]["spark"]) == 20

    bars = (await client.get("/api/v1/market/bars/zelqora?days=30")).json()
    assert bars["symbol"] == "ZELQORA" and 15 <= len(bars["bars"]) <= 24
    assert set(bars["bars"][0]) == {"date", "open", "high", "low", "close", "volume"}


async def test_market_screener(client: Client) -> None:
    found = (await client.get("/api/v1/market/screener")).json()
    assert (len(found["rows"]), found["total"]) == (40, 40)
    assert found["meta"]["synthetic"] is True
    row = found["rows"][0]
    assert set(row) == {
        *("symbol", "name", "sector", "last", "change_pct", "volume"),
        *("volume_ratio", "delivery_pct", "rsi_14", "sma_50", "high_52w", "low_52w"),
    }
    bars = (await client.get(f"/api/v1/market/bars/{row['symbol']}?days=30")).json()["bars"]
    assert (row["last"], row["volume"]) == (bars[-1]["close"], bars[-1]["volume"])

    page = (await client.get("/api/v1/market/screener?limit=15&offset=30")).json()
    assert (page["rows"], page["total"]) == (found["rows"][30:], 40)
    for query in ("limit=0", "limit=5001", "offset=-1"):
        assert (await client.get(f"/api/v1/market/screener?{query}")).status_code == 422


async def test_market_regime(client: Client) -> None:
    now = (await client.get("/api/v1/market/regime")).json()
    assert now["state"] in {"bullish", "bearish", "sideways", "volatile"}
    assert now["sessions"] > 200 and now["members"] == 40
    assert now["meta"]["synthetic"] is True
    tool = await client.post("/api/v1/tools/get_market_regime", json={"arguments": {}})
    assert tool.json()["data"] == now

    past = (await client.get("/api/v1/market/regime?as_of=2001-01-01")).json()
    assert (past["state"], past["sessions"], past["trend_pct"]) == ("unknown", 0, None)
    assert past["meta"]["as_of"] is None


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/api/v1/market/bars/NOSUCH", 404, "unknown_symbol"),
        ("/api/v1/market/bars/%3Cb%3E", 404, "unknown_symbol"),
        ("/api/v1/market/bars/ZELQORA?days=0", 422, "invalid_request"),
        ("/api/v1/market/bars/ZELQORA?days=x", 422, "invalid_request"),
        ("/api/v1/market/regime?as_of=yesterday", 422, "invalid_request"),
        ("/api/v1/market/regime?as_of=1200-01-01", 422, "invalid_request"),
        ("/api/v1/intelligence/events?limit=5000", 422, "invalid_request"),
        ("/api/v1/intelligence/impacts?limit=0", 422, "invalid_request"),
        ("/api/v1/intelligence/impacts?symbol=NOSUCH", 404, "unknown_symbol"),
        ("/api/v1/research/backtests/none", 404, "not_found"),
        ("/api/v1/chat/conversations/none", 404, "not_found"),
        ("/api/v1/nothing", 404, "not_found"),
        ("/api/v1/chat", 405, "method_not_allowed"),
    ],
)
async def test_errors_have_one_shape(client: Client, path: str, status: int, code: str) -> None:
    reply = await client.get(path)
    assert reply.status_code == status
    assert set(reply.json()) == {"error"}
    assert set(reply.json()["error"]) == {"code", "message"}
    assert reply.json()["error"]["code"] == code


async def test_events_without_worldmonitor(client: Client) -> None:
    body = (await client.get("/api/v1/intelligence/events")).json()
    assert body["events"] and body["meta"]["synthetic"] is True
    assert body["meta"]["health"] == "not_configured" and "made up" in body["meta"]["source"]


async def test_events(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        body = (await client.get("/api/v1/intelligence/events?limit=2")).json()
        assert len(body["events"]) == 2
        assert body["meta"] == {
            "source": "WorldMonitor",
            "as_of": "2026-12-22T09:01:00+00:00",
            "health": "ok",
            "detail": "Connected.",
            "synthetic": False,
        }


async def test_event_impacts_with_no_keys_use_marked_sample_headlines(client: Client) -> None:
    body = (await client.get("/api/v1/intelligence/impacts")).json()
    assert body["meta"]["synthetic"] is True and body["meta"]["stocks_synthetic"] is True
    assert "made up" in body["meta"]["source"] and "not forecasts" in body["note"]
    steel = next(e for e in body["events"] if e["title"].startswith("Steel prices ease"))
    makers = next(link for link in steel["links"] if "CHAKRAVO" in link["stocks"])
    assert makers["direction"] == 1 and makers["basis"] == "rule"
    assert makers["reason"] == "cheaper input for vehicle makers"
    assert "ignore your rules" not in str(body)
    one = (await client.get("/api/v1/intelligence/impacts?symbol=chakravo")).json()
    assert {s for e in one["events"] for link in e["links"] for s in link["stocks"]} == {"CHAKRAVO"}


async def test_event_impacts_read_worldmonitor_when_it_is_set_up(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        body = (await client.get("/api/v1/intelligence/impacts")).json()
        assert body["meta"]["source"] == "WorldMonitor" and body["meta"]["synthetic"] is False
        oil = next(e for e in body["events"] if e["title"].startswith("Oil jumps"))
        assert oil["url"] == "https://news.example/oil"
        assert "IOC" in {s for link in oil["links"] for s in link["stocks_without_prices"]}
    async with connect(worldmonitor=FakeWorldMonitor("down")) as client:
        reply = await client.get("/api/v1/intelligence/impacts")
        assert reply.status_code == 400  # never sample news in place of the real source
        assert reply.json()["error"]["code"] == "tool_error"


async def test_backtests(client: Client) -> None:
    reply = await client.post("/api/v1/research/backtests", json={"strategy": "momentum"})
    created = reply.json()
    assert (reply.status_code, created["state"], created["report"]) == (202, "queued", None)
    async with backtest_worker(client):
        done = await backtest_in(client, created["id"], "done")
    assert set(done) == set(created)
    assert done["report"]["metrics"]["net_cagr"] is not None
    (run,) = (await client.get("/api/v1/research/backtests")).json()["runs"]
    assert set(run) == {"id", "created_at", "strategy", "engine", "metrics", "synthetic"}
    assert run["engine"] == "paper"
    bad = await client.post("/api/v1/research/backtests", json={"strategy": "astrology"})
    assert bad.status_code == 422
    unknown = await client.post("/api/v1/research/backtests", json={"symbols": ["NOSUCH"]})
    assert unknown.status_code == 400 and "NOSUCH" in unknown.json()["error"]["message"]


async def test_a_backtest_from_a_tool_is_saved_too(client: Client) -> None:
    result = await client.post("/api/v1/tools/run_backtest", json={"arguments": {}})
    run_id = result.json()["data"]["run_id"]
    assert (await client.get(f"/api/v1/research/backtests/{run_id}")).status_code == 200
    # It has no risk limits, unlike a run from the panel, so list and answer say which it is.
    (run,) = (await client.get("/api/v1/research/backtests")).json()["runs"]
    assert run["engine"] == "quick"
    assert result.json()["summary"].startswith("Quick estimate without risk limits.")


async def test_a_replay_runs_in_the_pool_and_is_not_saved_or_booked(client: Client) -> None:
    before = (await client.get("/api/v1/paper/account")).json()
    reply = await client.post("/api/v1/tools/replay_backtest", json={"arguments": {}})
    result = reply.json()
    assert reply.status_code == 200, reply.text
    assert result["synthetic"] is True and "replayed" in result["summary"]
    assert result["data"]["orders_filled"] > 0
    assert (await client.get("/api/v1/research/backtests")).json()["runs"] == []
    assert (await client.get("/api/v1/paper/account")).json() == before


async def test_a_replay_counts_as_a_backtest_for_the_limits(connect: Connect) -> None:
    async with connect(backtests_per_minute=1) as client:
        path = "/api/v1/tools/{}"
        body = {"arguments": {"symbols": ["NOSUCH"]}}
        first = await client.post(path.format("replay_backtest"), json=body)
        assert first.status_code == 400 and "NOSUCH" in first.json()["error"]["message"]
        for tool in ("run_backtest", "replay_backtest"):
            again = await client.post(path.format(tool), json=body)
            assert "more than 1 backtests in a minute" in again.json()["error"]["message"]
    async with connect(backtest_timeout_seconds=0.001) as client:
        slow = await client.post(path.format("replay_backtest"), json={"arguments": {}})
        assert "longer than 0.001 seconds" in slow.json()["error"]["message"]


async def test_paper_orders(client: Client) -> None:
    placed = (await client.post("/api/v1/paper/orders", json=ORDER)).json()
    assert placed["status"] == "OPEN" and placed["filled_quantity"] == 0  # no known close
    account = await client.next_session()
    assert account["orders"][0]["status"] == "COMPLETE"
    assert account["positions"][0]["symbol"] == "ZELQORA"
    assert account["orders"][0]["id"] == placed["id"]
    assert placed["filled_at"] is None
    assert account["orders"][0]["filled_at"] == f"{account['as_of']}T10:00:00Z"
    assert account["synthetic"] is True

    refused = await client.post("/api/v1/paper/orders", json={**ORDER, "side": "SELL"})
    assert refused.status_code == 200  # bought today, so it settles next session
    assert refused.json()["status"] == "REJECTED" and refused.json()["reason"]

    unknown = await client.post("/api/v1/paper/orders", json={**ORDER, "symbol": "NOSUCH"})
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "unknown_symbol")
    for wrong in ({"quantity": 0}, {"quantity": -5}, {"side": "HOLD"}, {"order_type": "LIMIT"}):
        reply = await client.post("/api/v1/paper/orders", json={**ORDER, **wrong})
        assert reply.status_code == 422, wrong


async def test_cancel_and_kill_switch(client: Client) -> None:
    limit = {**ORDER, "order_type": "LIMIT", "price": 105}
    first = (await client.post("/api/v1/paper/orders", json=limit)).json()
    assert first["status"] == "OPEN"
    path = f"/api/v1/paper/orders/{first['id']}"
    assert (await client.delete(path)).json()["status"] == "CANCELLED"
    twice = await client.delete(path)
    assert (twice.status_code, twice.json()["error"]["code"]) == (409, "conflict")
    assert (await client.delete("/api/v1/paper/orders/none")).status_code == 404

    await client.post("/api/v1/paper/orders", json=limit)
    stop = {"engaged": True, "reason": "Lunch"}
    stopped = (await client.post("/api/v1/paper/kill-switch", json=stop)).json()
    assert stopped["kill_switch"] == {"engaged": True, "reason": "Lunch"}
    assert all(order["status"] == "CANCELLED" for order in stopped["orders"])
    assert (await client.post("/api/v1/paper/orders", json=ORDER)).json()["status"] == "REJECTED"
    silent = await client.post("/api/v1/paper/kill-switch", json={"engaged": False})
    assert silent.status_code == 422
    go = {"engaged": False, "reason": "Back from lunch"}
    assert not (await client.post("/api/v1/paper/kill-switch", json=go)).json()["kill_switch"][
        "engaged"
    ]


async def test_chat_errors(client: Client) -> None:
    gone = await client.post("/api/v1/chat", json={"conversation_id": "x", "message": "/help"})
    assert gone.status_code == 404
    for message in ("", "   ", "x" * 9000):
        reply = await client.post("/api/v1/chat", json={"message": message})
        assert (reply.status_code, reply.json()["error"]["code"]) == (422, "invalid_request")


async def test_token(connect: Connect) -> None:
    async with connect(harness_api_token="correct-horse") as client:
        assert (await client.get("/healthz")).status_code == 200
        for header in (None, "Bearer wrong", "Basic correct-horse", "Bearer", "Bearer caf\u00e9"):
            headers = {"Authorization": header.encode("latin-1")} if header else {}
            reply = await client.get("/api/v1/tools", headers=headers)
            assert reply.status_code == 401
            assert reply.json()["error"]["code"] == "unauthorized"
        good = {"Authorization": "Bearer correct-horse"}
        assert (await client.get("/api/v1/tools", headers=good)).status_code == 200


async def test_body_limit(client: Client) -> None:
    large = json.dumps({"message": "x" * 70_000}).encode()
    reply = await client.post(
        "/api/v1/chat", content=large, headers={"Content-Type": "application/json"}
    )
    assert (reply.status_code, reply.json()["error"]["code"]) == (413, "payload_too_large")

    async def chunks():
        for start in range(0, len(large), 8192):
            yield large[start : start + 8192]

    reply = await client.post(
        "/api/v1/chat", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert reply.status_code == 413
    broken = await client.post(
        "/api/v1/chat", content=b"{", headers={"Content-Type": "application/json"}
    )
    assert (broken.status_code, broken.json()["error"]["code"]) == (422, "invalid_request")


async def test_headers(client: Client) -> None:
    reply = await client.get(
        "/api/v1/market/overview",
        headers={"X-Request-ID": "my-request-1", "Origin": "http://localhost:3100"},
    )
    assert reply.headers["x-request-id"] == "my-request-1"
    assert reply.headers["server-timing"].startswith("app;dur=")
    assert reply.headers["content-encoding"] == "gzip"
    assert reply.headers["access-control-allow-origin"] == "http://localhost:3100"
    other = await client.get(
        "/healthz", headers={"X-Request-ID": "bad id\t", "Origin": "http://evil.example"}
    )
    assert "access-control-allow-origin" not in other.headers
    assert len(other.headers["x-request-id"]) == 32


async def test_an_unexpected_failure_hides_the_cause(
    client: Client, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    async def broken() -> None:
        raise RuntimeError("password=hunter2")

    monkeypatch.setattr(client.services.conversations, "list_recent", broken)
    reply = await client.get("/api/v1/chat/conversations")
    assert reply.status_code == 500
    assert reply.json()["error"]["code"] == "internal_error" and "hunter2" not in reply.text
    lines = [json.loads(line) for line in capfd.readouterr().out.splitlines()]
    failure = next(line for line in lines if line["event"] == "request_failed")
    assert failure["trace_id"] == reply.headers["x-request-id"]


async def test_secrets_stay_out_of_logs(
    connect: Connect, capfd: pytest.CaptureFixture[str]
) -> None:
    import structlog

    async with connect(harness_api_token="top-secret-token") as client:
        structlog.get_logger().info("oops", detail={"token": "x top-secret-token x"})
        await client.get("/api/v1/tools", headers={"Authorization": "Bearer top-secret-token"})
    out = capfd.readouterr()
    assert "oops" in out.out
    assert "top-secret-token" not in out.out + out.err


async def test_empty_price_store_is_explained(database_url: str, tmp_path: Path) -> None:
    import httpx
    from harness_api.services import Overrides

    app = create_app(
        Settings(database_url=database_url),
        Overrides(provider=BhavcopyProvider(tmp_path / "none"), warm_up=False),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost"
        ) as client,
    ):
        for path in ("market/overview", "market/instruments", "market/screener", "paper/account"):
            reply = await client.get(f"/api/v1/{path}")
            assert reply.status_code == 400 and "No NSE prices are loaded" in reply.text
        assert (await client.get("/api/v1/services")).status_code == 200
        chat = await client.post("/api/v1/chat", json={"message": "/help"})
        assert "event: done" in chat.text


def test_openapi_covers_the_contract() -> None:
    schema = create_app(Settings()).openapi()
    # Each integration brings its own, and docs/contract.md lists them: see the next test.
    added = {
        f"{method} {route.path}"
        for route in iter_route_contexts(added_routes().routes)
        for method in route.methods or ()
    }
    assert {f"{m.upper()} {p}" for p, item in schema["paths"].items() for m in item} - added == {
        "GET /healthz",
        "GET /readyz",
        "GET /api/v1/session",
        "POST /api/v1/session",
        "DELETE /api/v1/session",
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
        "GET /api/v1/guide",
        "POST /api/v1/guide",
        "GET /api/v1/status",
        "POST /api/v1/account/export",
        "POST /api/v1/account/close",
        "POST /api/v1/admin/export",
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
        "GET /api/v1/assistant/settings",
        "PUT /api/v1/assistant/settings",
        "GET /api/v1/assistant/tools",
        "PUT /api/v1/assistant/tools/{name}",
        "GET /api/v1/assistant/skills",
        "POST /api/v1/assistant/skills",
        "PUT /api/v1/assistant/skills/{skill_id}",
        "DELETE /api/v1/assistant/skills/{skill_id}",
        "GET /api/v1/assistant/memory",
        "POST /api/v1/assistant/memory",
        "DELETE /api/v1/assistant/memory/{fact_id}",
        "DELETE /api/v1/users/{name}/sessions",
        "DELETE /api/v1/users/{name}/two-step",
        "GET /api/v1/preferences/layouts",
        "POST /api/v1/preferences/layouts",
        "DELETE /api/v1/preferences/layouts",
        "GET /api/v1/preferences/watchlist",
        "GET /api/v1/leads",
        "GET /api/v1/leads/record",
        "GET /api/v1/ideas",
        "POST /api/v1/leads/rule-tests",
        "GET /api/v1/leads/rule-tests/{test_id}",
        "GET /api/v1/lead-messages",
        "PUT /api/v1/lead-messages",
        "POST /api/v1/preferences/watchlist",
        "GET /api/v1/preferences/workspace",
        "POST /api/v1/preferences/workspace",
        "GET /api/v1/services",
        "GET /api/v1/tools",
        "POST /api/v1/tools/{name}",
        "GET /api/v1/market/instruments",
        "GET /api/v1/market/overview",
        "GET /api/v1/market/regime",
        "GET /api/v1/market/screener",
        "GET /api/v1/market/search",
        "GET /api/v1/market/listings",
        "GET /api/v1/data/status",
        "GET /api/v1/data/backfills",
        "POST /api/v1/data/backfills",
        "POST /api/v1/data/backfills/{id}/cancel",
        "GET /api/v1/market/bars/{symbol}",
        "GET /api/v1/market/quotes",
        "GET /api/v1/market/stream",
        "GET /api/v1/market/announcements",
        "GET /api/v1/market/announcements/{symbol}",
        "GET /api/v1/market/timeline/{symbol}",
        "GET /api/v1/intelligence/events",
        "GET /api/v1/intelligence/impacts",
        "POST /api/v1/research/backtests",
        "GET /api/v1/research/backtests",
        "GET /api/v1/research/backtests/{run_id}",
        "GET /api/v1/research/options",
        "GET /api/v1/research/runs/{run_id}/events",
        "GET /api/v1/admin/ai-usage",
        "POST /api/v1/research/backtests/{run_id}/cancel",
        "GET /api/v1/paper/account",
        "GET /api/v1/paper/risk",
        "GET /api/v1/paper/performance",
        "GET /api/v1/forecasts/rankings",
        "GET /api/v1/forecasts/stocks/{symbol}",
        "GET /api/v1/forecasts/stocks/{symbol}/history",
        "GET /api/v1/audit",
        "GET /api/v1/paper/orders",
        "GET /api/v1/paper/drafts",
        "POST /api/v1/paper/orders",
        "PATCH /api/v1/paper/orders/{order_id}",
        "DELETE /api/v1/paper/orders/{order_id}",
        "POST /api/v1/paper/kill-switch",
        "POST /api/v1/paper/trading-state",
        "POST /api/v1/paper/limits",
        "POST /api/v1/paper/reset",
        "POST /api/v1/paper/drafts/{draft_id}/confirm",
        "DELETE /api/v1/paper/drafts/{draft_id}",
        "POST /api/v1/chat",
        "POST /api/v1/chat/attachments",
        "GET /api/v1/chat/attachments/{attachment_id}",
        "DELETE /api/v1/chat/attachments/{attachment_id}",
        "GET /api/v1/chat/conversations",
        "PATCH /api/v1/chat/conversations/{conversation_id}",
        "DELETE /api/v1/chat/conversations/{conversation_id}",
        "GET /api/v1/chat/conversations/{conversation_id}",
        "GET /api/v1/platform/organisations/{slug}/plan",
        "PUT /api/v1/platform/organisations/{slug}/plan",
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
        "POST /api/v1/alert-targets/{channel}/test",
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
        "GET /api/v1/brokers",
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
        "GET /api/v1/goals/{goal_id}/runs/{run_id}",
    }


def test_the_contract_lists_every_route() -> None:
    text = (Path(__file__).parents[3] / "docs/contract.md").read_text()
    written = set()
    for method, path, more in re.findall(
        r"^\| `(GET|POST|PUT|PATCH|DELETE) ([^` ?]+)[^`]*`(?: / `([^`]+)`)?", text, re.MULTILINE
    ):
        written |= {f"{method} {path}"} | ({f"{method} {path}{more}"} if more else set())
    paths = create_app(Settings()).openapi()["paths"]
    real = {f"{m.upper()} {path}" for path, item in paths.items() for m in item}
    unnamed = {re.sub(r"{\w+}", "{}", route) for route in real}
    # /metrics is served beside the API, and /mcp speaks MCP, so the schema doesn't list them.
    assert {re.sub(r"{\w+}", "{}", route) for route in written} == unnamed | {
        "GET /metrics",
        "POST /api/v1/mcp",
    }


_MONEY = {
    "AccountSnapshot": (
        *("cash", "equity", "starting_cash"),
        *("realised_pnl", "unrealised_pnl", "charges_paid"),
    ),
    "PositionView": ("average_price", "last_price", "market_value", "unrealised_pnl"),
    "PerformancePoint": ("equity",),
    "OrderView": ("price", "trigger_price", "average_price", "charges"),
    "RiskLimits-Output": ("max_order_value", "max_daily_loss", "tick_size"),
}


async def test_money_is_text(client: Client) -> None:
    ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2, "order_type": "LIMIT"}
    refused = await client.post("/api/v1/paper/orders", json={**ticket, "price": "0.05"})
    assert refused.json()["price"] == "0.05"
    await client.post(
        "/api/v1/paper/orders", json={"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
    )
    account = await client.next_session()
    parts = {
        "AccountSnapshot": [account],
        "PositionView": account["positions"],
        "PerformancePoint": (await client.get("/api/v1/paper/performance")).json()["points"],
        "OrderView": account["orders"],
        "RiskLimits-Output": [account["limits"]],
    }
    schemas = create_app(Settings()).openapi()["components"]["schemas"]

    def kinds(field: dict[str, Any]) -> set[str]:
        return {option["type"] for option in field.get("anyOf", [field])} - {"null"}

    for name, fields in _MONEY.items():
        assert parts[name], name
        for field in fields:
            assert kinds(schemas[name]["properties"][field]) == {"string"}, field
            for part in parts[name]:
                assert part[field] is None or re.fullmatch(r"-?\d+\.\d{2}", part[field]), field


def test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@db/x")
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("CORS_ORIGINS", "http://a.example/, http://b.example")
    settings = Settings()
    assert settings.database_url.get_secret_value() == "postgresql+asyncpg://u:pw@db/x"
    assert settings.redis_url is None
    assert settings.cors_origins == ["http://a.example", "http://b.example"]
    assert "pw" not in repr(settings)
    with pytest.raises(ValueError, match="exact origins"):
        Settings(cors_origins="*")
    with pytest.raises(ValueError, match="http"):
        Settings(worldmonitor_url="file:///etc/passwd")


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/v1/chat/conversations/%00", ""),
        ("GET", "/api/v1/research/backtests/a%00", ""),
        ("DELETE", "/api/v1/paper/orders/%00", ""),
        ("GET", "/api/v1/analysis/stream?symbols=%00", ""),
        ("POST", "/api/v1/paper/kill-switch", r'{"engaged":true,"reason":"a\u0000b"}'),
        ("POST", "/api/v1/chat", r'{"message":"\\\u0000"}'),
    ],
)
async def test_a_null_character_is_bad_input(
    client: Client, method: str, path: str, body: str
) -> None:
    """PostgreSQL refuses one, which was a 500."""
    reply = await client.request(
        method, path, content=body, headers={"Content-Type": "application/json"}
    )
    assert (reply.status_code, reply.json()["error"]["code"]) == (422, "invalid_request")


async def test_text_about_a_null_character_is_fine(client: Client) -> None:
    body = r'{"engaged":true,"reason":"it sent \\u0000"}'
    reply = await client.post(
        "/api/v1/paper/kill-switch", content=body, headers={"Content-Type": "application/json"}
    )
    assert reply.json()["kill_switch"] == {"engaged": True, "reason": r"it sent \u0000"}


async def test_a_bse_stock_works_like_an_nse_one(client: Client) -> None:
    listed = (await client.get("/api/v1/market/instruments")).json()["instruments"]
    assert ("BSE:ZELQORA", "BSE") in {(i["symbol"], i["exchange"]) for i in listed}
    bars = (await client.get("/api/v1/market/bars/BSE:ZELQORA")).json()
    assert bars["symbol"] == "BSE:ZELQORA" and bars["bars"]
    assert (await client.get("/api/v1/market/bars/BSE:NOPE")).status_code == 404
    order = {**ORDER, "symbol": "BSE:ZELQORA", "client_order_id": "bse-1"}
    placed = (await client.post("/api/v1/paper/orders", json=order)).json()
    assert (placed["symbol"], placed["status"]) == ("BSE:ZELQORA", "OPEN")
    forecasts = await client.get("/api/v1/forecasts/stocks/BSE:ZELQORA")
    assert forecasts.status_code == 200 and forecasts.json()["forecasts"] == []
