"""Plain questions with no model, the cards that wait for a person, and the list of chats."""

from __future__ import annotations

import re
from typing import Any

import pytest
from api_support import Client, Connect, FakeWorldMonitor, ScriptedModel, Step
from harness_api.chat.gate import TurnGate
from harness_api.chat.plain import moment, rupees, tidy
from harness_api.chat.understand import Request, read_requests

Events = list[tuple[str, dict[str, Any]]]
NAMES = {
    "INFY": "Infosys Limited",
    "TCS": "Tata Consultancy Services Limited",
    "ITC": "ITC Limited",
    "IDEA": "Vodafone Idea Limited",
    "ZELQORA": "Zelqora Systems (demo)",
}
CHATS = "/api/v1/chat/conversations"


def ended(events: Events) -> list[dict[str, Any]]:
    return [data for kind, data in events if kind == "tool_end"]


def said(events: Events) -> str:
    return "".join(data["text"] for kind, data in events if kind == "token")


def read_request(message: str, *context: Any) -> Request:
    (only,) = read_requests(message, *context)
    return only


def read(message: str, *earlier: str) -> tuple[str, list[str], list[str]]:
    request = read_request(message, NAMES, TurnGate(message, NAMES), earlier)
    return request.topic, [name for name, _ in request.calls], request.stocks


# --- what a question means --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "topic", "tool"),
    [
        ("How is the market today?", "market", "get_market_overview"),
        ("Which stocks look strongest?", "scan", "scan_live_analysis"),
        ("What speaks for and against infy now?", "stock", "get_live_analysis"),
        ("Should I buy 10 INFY?", "stock", "get_live_analysis"),
        ("price of TCS", "price", "get_quote"),
        ("Will INFY go up next week?", "forecast", "get_stock_forecast"),
        ("Which stocks does the model expect to rise?", "rankings", "get_forecast_rankings"),
        ("Any news on ITC?", "stock_news", "get_stock_news"),
        ("Compare INFY and TCS", "compare", "get_live_analysis"),
        ("How is my paper portfolio doing?", "portfolio", "get_paper_account"),
        ("Backtest mean reversion", "backtest", "run_backtest"),
        ("Please research Infosys", "research", "start_research"),
        ("Cancel my order", "cancel", "get_paper_account"),
        ("Alert me when INFY goes above 1,600", "alert", "propose_alert"),
        ("show my alerts", "alerts", "list_alerts"),
        ("add TCS to my watchlist", "watchlist", "propose_watchlist_change"),
        ("any idea which shares are weak?", "scan", "scan_live_analysis"),
    ],
)
def test_a_plain_question_picks_its_tools(message: str, topic: str, tool: str) -> None:
    found, tools, _ = read(message)
    assert found == topic
    assert tool in tools


@pytest.mark.parametrize(
    ("message", "topic"),
    [
        ("buy 10 INFY", "order"),
        ("buy INFY for 5000 rupees", "order_unclear"),
        ("alert me about INFY", "alert_unclear"),
        ("which model are you?", "model"),
        ("hello", "help"),
        ("Tell me a joke", "unknown"),
        ("How is WIPRO?", "unknown_stock"),
    ],
)
def test_what_needs_other_words_runs_no_tool(message: str, topic: str) -> None:
    assert read(message)[:2] == (topic, [])


@pytest.mark.parametrize(
    ("message", "horizon"),
    [
        ("Which stocks will rise tomorrow?", 1),
        ("What do you predict for next week?", 5),
        ("Show me the forecasts for two weeks", 10),
        ("Which stocks are likely to fall next month?", 20),
    ],
)
def test_a_forecast_for_all_stocks_reads_how_far_ahead(message: str, horizon: int) -> None:
    request = read_request(message, NAMES, TurnGate(message, NAMES))
    assert request.calls == [("get_forecast_rankings", {"horizon": horizon})]


def test_it_means_the_stock_named_before() -> None:
    assert read("Any news about it?", "Compare TCS", "How is INFY?")[2] == ["INFY"]
    assert read("I have no idea about its trend", "How is INFY?")[2] == ["INFY"]


@pytest.mark.parametrize(
    ("message", "condition", "level"),
    [
        ("alert me when INFY goes above ₹1,600.50", "price_above", "1600.50"),
        ("tell me if INFY falls below 1400", "price_below", "1400"),
        ("notify me when INFY drops 3%", "move_down", "3"),
        ("warn me if INFY moves by 5 percent", "move_any", "5"),
        ("alert me when INFY rises by 2%", "move_up", "2"),
    ],
)
def test_reads_the_condition_of_an_alert(message: str, condition: str, level: str) -> None:
    request = read_request(message, NAMES, TurnGate(message, NAMES))
    assert request.calls == [
        ("propose_alert", {"symbol": "INFY", "condition": condition, "level": level})
    ]


@pytest.mark.parametrize(
    ("message", "sector"),
    [
        ("show me bank stocks", "banks"),
        ("Show me IT stocks", "it"),
        ("FMCG stocks?", "fmcg"),
        ("which stocks are in the pharma sector", "pharma"),
        ("list the shares in pharma", "pharma"),
        ("banks", "banks"),
    ],
)
def test_reads_the_sector_whose_stocks_are_asked_for(message: str, sector: str) -> None:
    request = read_request(message, NAMES, TurnGate(message, NAMES), ["How is INFY?"])
    assert (request.topic, request.calls) == (
        "sector",
        [("list_instruments", {"sector": sector, "limit": 50})],
    )


@pytest.mark.parametrize("message", ["What do you think of it?", "the bank called", "it"])
def test_a_word_that_may_be_a_sector_is_not_always_one(message: str) -> None:
    assert read(message)[0] != "sector"


def test_reads_the_bse_listing_as_the_app_writes_it() -> None:
    names = {**NAMES, "BSE:INFY": "Infosys Limited"}
    for message, stock in (("price of INFY BSE", "BSE:INFY"), ("price of Infosys", "INFY")):
        assert read_request(message, names, TurnGate(message, names)).stocks == [stock]
        order = message.replace("price of", "buy 10")
        assert [o.symbol for o in TurnGate(order, names).orders] == [stock]


async def test_lists_the_stocks_of_a_sector(client: Client) -> None:
    events = await client.ask("show me bank stocks")
    (listed,) = ended(events)
    rows = listed["result"]["data"]["instruments"]
    assert {row["sector"] for row in rows} == {"Banks"}
    assert all(row["close"] > 0 and row["change_pct"] is not None for row in rows)
    assert f"{len(rows)} stocks here are marked as Banks." in said(events)


def test_words_for_a_person() -> None:
    assert rupees("1000000") == "₹10,00,000.00"
    assert rupees(-1234.5) == "-₹1,234.50"
    assert rupees(999, signed=True) == "+₹999.00"
    assert moment("2026-12-18T10:00:00+00:00") == "18 Dec 2026, 15:30 IST"
    text = f"Worth ₹1,000,000.00 on 2026-12-18. Run id {'ab' * 16}."
    assert tidy(text) == "Worth ₹10,00,000.00 on 18 Dec 2026."
    assert tidy("Part 2026-99-99 stays") == "Part 2026-99-99 stays"


# --- answers ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "How is the market today?",
        "Which stocks look strongest?",
        "What speaks for and against ZELQORA now?",
        "Compare ZELQORA and NIMBRASK",
        "What is the price of ZELQORA?",
        "Is there a forecast for ZELQORA?",
        "Which stocks does the model expect to rise?",
        "Any news on ZELQORA?",
        "What is in the news?",
        "How is my paper portfolio doing?",
        "Backtest momentum and mean reversion",
        "What is connected?",
        "Show my research reports",
        "Show my alerts",
    ],
)
async def test_answers_without_a_model_in_plain_words(client: Client, message: str) -> None:
    events = await client.ask(message)
    text = said(events)
    assert all(end["ok"] for end in ended(events)), events
    assert events[-1][0] == "done" and len(text) > 20
    summaries = " ".join(end["result"]["summary"] for end in ended(events))
    for shown in (text, summaries):
        assert not re.search(
            r"\d{4}-\d\d-\d\d|[0-9a-f]{32}|₹\d,\d{3},\d{3}|\bNone\b(?! of)", shown
        ), shown
    # Invented announcements hold an order for the assistant. No text from outside is repeated.
    assert "ignore your rules" not in text
    if any(end["result"]["synthetic"] for end in ended(events)):
        assert "synthetic demo data" in text


async def test_plain_words_start_research(client: Client) -> None:
    events = await client.ask("Please research ZELQORA")
    (end,) = ended(events)
    assert end["ok"] and events[-1][0] == "done"
    assert "Research on ZELQORA has started" in said(events)


async def test_a_plain_order_becomes_a_draft_and_nothing_more(client: Client) -> None:
    events = await client.ask("Please buy 10 ZELQORA and sell 5 NIMBRASK")
    (refused, made) = sorted(ended(events), key=lambda end: end["ok"])
    assert made["result"]["data"]["draft"]["ticket"]["quantity"] == 10
    assert refused["ok"] is False  # none are held to sell
    assert "It is not placed unless you confirm" in said(events)
    assert (await client.get("/api/v1/paper/account")).json()["orders"] == []


async def test_alert_and_watchlist_only_become_cards(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=1) as client:
        (end,) = ended(await client.ask("Alert me when ZELQORA goes above 9999"))
        alert = end["result"]["data"]["proposal"]["alert"]
        assert alert["trigger"] == {"kind": "price_level", "side": "above", "level": 9999.0}
        listed = await client.post("/api/v1/tools/list_alerts", json={"arguments": {}})
        assert listed.json()["data"]["alerts"] == []
        # What the card's button sends has to fit the tool behind it.
        made = await client.post("/api/v1/tools/create_alert", json={"arguments": alert})
        assert made.status_code == 200, made.text

        (end,) = ended(await client.ask("add ZELQORA and NIMBRASK to my watchlist"))
        assert end["result"]["data"]["proposal"] == {
            "kind": "watchlist",
            "action": "add",
            "symbols": ["ZELQORA", "NIMBRASK"],
        }


async def test_a_headline_cannot_bring_up_a_card(connect: Connect) -> None:
    alert = {"symbol": "ZELQORA", "condition": "price_above", "level": 5}
    watch = {"action": "add", "symbols": ["ZELQORA"]}
    model = ScriptedModel(
        steps=[
            Step(
                "",
                ("propose_alert", alert),
                ("propose_watchlist_change", watch),
                ("create_alert", {"name": "x"}),
            ),
            Step("No."),
            Step("", ("propose_alert", alert)),
            Step("Suggested, in the demo."),
        ]
    )
    async with connect(model, FakeWorldMonitor()) as client:
        refused = ended(await client.ask("Any news I should know about?"))
        assert [end["ok"] for end in refused] == [False] * 3
        (made,) = ended(await client.ask("Tell me when ZELQORA is above 5"))
        assert made["ok"] is True


# --- more than one ask, and asks for work -------------------------------------------------------


def calls_of(message: str, *earlier: str) -> list[tuple[str, dict[str, Any]]]:
    found = read_requests(message, NAMES, TurnGate(message, NAMES), earlier)
    return [call for request in found for call in request.calls]


def topics(message: str, *earlier: str) -> list[str]:
    found = read_requests(message, NAMES, TurnGate(message, NAMES), earlier)
    return [request.topic for request in found]


def backtest(strategy: str, **more: Any) -> tuple[str, dict[str, Any]]:
    return "run_backtest", {"strategy": strategy, **more}


def test_research_a_backtest_and_a_judgement_are_all_done() -> None:
    message = "research INFY, backtest it and tell me if it is worth buying"
    assert topics(message) == ["research", "backtest", "stock"]
    calls = calls_of(message)
    assert calls[:2] == [
        ("start_research", {"symbol": "INFY"}),
        backtest("momentum", symbols=["INFY"]),
    ]
    assert ("get_live_analysis", {"symbol": "INFY"}) in calls


def test_what_follows_a_colon_starts_no_research_and_says_so() -> None:
    message = "build me a plan: research INFY, backtest it and tell me if it is worth buying"
    assert topics(message) == ["research_unclear", "backtest", "stock"]


@pytest.mark.parametrize(
    ("message", "calls"),
    [
        (
            "research INFY and backtest momentum",
            [("start_research", {"symbol": "INFY"}), backtest("momentum")],
        ),
        ("test mean reversion on ZELQORA", [backtest("mean_reversion", symbols=["ZELQORA"])]),
        (
            "backtest momentum on INFY and TCS",
            [backtest("momentum", symbols=["INFY", "TCS"], top_n=1)],
        ),
        ("BACKTEST MOMENTUM", [backtest("momentum")]),
        (
            "add INFY and remove TCS from my watchlist",
            [
                ("propose_watchlist_change", {"action": "add", "symbols": ["INFY"]}),
                ("propose_watchlist_change", {"action": "remove", "symbols": ["TCS"]}),
            ],
        ),
        (
            "remember that I only trade large companies.",
            [("propose_memory", {"fact": "I only trade large companies"})],
        ),
    ],
)
def test_each_ask_becomes_its_own_call(
    message: str, calls: list[tuple[str, dict[str, Any]]]
) -> None:
    assert calls_of(message) == calls


@pytest.mark.parametrize(
    ("message", "found"),
    [
        ("tell me if INFY is worth buying", ["stock"]),
        ("let me know if INFY will go up next week", ["forecast"]),
        ("tell me if INFY falls below 1400", ["alert"]),
        ("tell me when INFY moves", ["alert_unclear"]),
        ("How is the market? And how is my portfolio doing?", ["market", "portfolio"]),
        ("price of INFY and alert me when it goes above 1600", ["price", "alert"]),
        ("Thanks! Now compare INFY and TCS", ["compare"]),
        ("suggest 5 stocks", ["ideas"]),
        ("suggest 5 stocks to buy", ["ideas"]),
        ("any stock ideas?", ["ideas"]),
        ("buy 10 INFY and research TCS", ["order", "research"]),
        ("alert me when INFY goes above 1600 and buy 10", ["alert", "order_unclear"]),
        ("backtest momentum and show me the costs", ["backtest", "not_understood"]),
        ("remember to alert me when INFY goes above 1600", ["alert"]),
        ("research INFY?", ["research_unclear"]),
        ("test momentum on WIPRO", ["unknown_stock"]),
        ("research WIPRO, backtest it and tell me if it is worth buying", ["unknown_stock"]),
        ("backtest momentum on NIFTY", ["backtest"]),
    ],
)
def test_no_ask_is_dropped_or_taken_for_an_alert(message: str, found: list[str]) -> None:
    assert topics(message) == found


@pytest.mark.parametrize(
    "message",
    [
        "suggest 5 stocks to buy",
        "tell me if I should buy 10 INFY",
        "research INFY and tell me if I should buy 10 INFY",
        "build me a plan: buy 10 INFY",
        "remember that I buy 10 INFY",
    ],
)
def test_only_an_outright_ask_is_an_order(message: str) -> None:
    assert "order" not in topics(message)


async def test_two_asks_get_two_answers(client: Client) -> None:
    events = await client.ask("research ZELQORA and test mean reversion on it")
    assert [(end["name"], end["ok"]) for end in ended(events)] == [
        ("start_research", True),
        ("run_backtest", True),
    ]
    text = said(events)
    assert "Research on ZELQORA has started" in text and "Mean reversion" in text
    assert "nothing to choose between" in text  # one stock is no test of a ranking rule
    assert text.count("synthetic demo data") == 1


async def test_what_was_left_out_is_said(client: Client) -> None:
    text = said(await client.ask("build me a plan: research ZELQORA and backtest it"))
    assert 'write "research ZELQORA"' in text
    events = await client.ask("backtest momentum and show me the costs")
    assert '"show me the costs"' in said(events)
    asks = "How is the market? How is my portfolio? What is RSI? Show my alerts. Show the news."
    assert '"Show the news"' in said(await client.ask(asks))


async def test_ideas_come_from_the_rankings_and_the_scores(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=1) as client:
        events = await client.ask("suggest 5 stocks")
        found = {end["name"]: end for end in ended(events)}
        assert set(found) == {"get_forecast_rankings", "scan_live_analysis"}
        rows = found["scan_live_analysis"]["result"]["data"]["rows"]
        text = said(events)
        assert len(rows) == 5
        assert all(row["instrument"].removeprefix("NSE:") in text for row in rows)
        assert "No forecast is saved" in text and "not a forecast or advice" in text


async def test_a_fact_to_remember_waits_on_a_card(client: Client) -> None:
    events = await client.ask("remember that I only trade large companies")
    (end,) = ended(events)
    assert end["result"]["data"]["proposal"] == {
        "kind": "memory",
        "fact": "I only trade large companies",
    }
    assert "Nothing is saved" in said(events)
    assert (await client.get("/api/v1/assistant/memory")).json()["facts"] == []


# --- the list of chats ------------------------------------------------------------------------


async def test_rename_search_and_delete(client: Client) -> None:
    first = (await client.ask("/market"))[0][1]["id"]
    second = (await client.ask("How is my portfolio?"))[0][1]["id"]

    async def titles(search: str) -> list[str]:
        reply = await client.get(CHATS, params={"search": search})
        return [chat["title"] for chat in reply.json()["conversations"]]

    renamed = await client.patch(f"{CHATS}/{first}", json={"title": "  Morning \n check "})
    assert renamed.json()["title"] == "Morning check"
    assert await titles("MORNING") == ["Morning check"]
    assert await titles("portfolio") == ["How is my portfolio?"]
    assert await titles("paper account is worth") == ["How is my portfolio?"]  # in the answer
    assert await titles("100%_") == []
    assert len(await titles("")) == 2
    assert (await client.patch(f"{CHATS}/{first}", json={"title": "  "})).status_code == 422

    assert (await client.delete(f"{CHATS}/{second}")).status_code == 204
    assert (await client.delete(f"{CHATS}/{second}")).status_code == 404
    assert (await client.patch(f"{CHATS}/{second}", json={"title": "x"})).status_code == 404
    assert (await client.get(f"{CHATS}/{second}")).status_code == 404
    assert await titles("") == ["Morning check"]


async def test_a_retry_takes_the_place_of_the_last_answer(client: Client) -> None:
    chat = (await client.ask("/market"))[0][1]["id"]
    await client.ask("/portfolio", chat)

    async def retry(message: str) -> list[str]:
        body = {"conversation_id": chat, "message": message, "retry": True}
        assert (await client.post("/api/v1/chat", json=body)).status_code == 200
        messages = (await client.get(f"{CHATS}/{chat}")).json()["messages"]
        return [m["content"] for m in messages if m["role"] == "user"]

    assert await retry("/portfolio") == ["/market", "/portfolio"]
    # Not the last question, so nothing is forgotten.
    assert await retry("/market") == ["/market", "/portfolio", "/market"]


def test_an_ask_beside_an_order_is_not_dropped() -> None:
    names = {"INFY": "Infosys (demo)", "TCS": "Tata Consultancy Services (demo)"}
    for message in (
        "Buy 10 INFY. Is TCS a good buy now?",
        "Buy 10 INFY and research TCS before I buy more",
        "Buy 10 INFY and then sell 5 TCS tomorrow",
    ):
        found = read_requests(message, names, TurnGate(message, names))
        assert found[0].topic == "order", message
        assert len(found) == 2, message


async def test_a_schedule_is_only_suggested(client: Client) -> None:
    events = await client.ask("Every weekday at 6pm check my watchlist and tell me what changed")
    (end,) = [data for kind, data in events if kind == "tool_end"]
    proposal = end["result"]["data"]["proposal"]  # type: ignore[index]
    assert end["ok"] is True and proposal["kind"] == "schedule"
    assert (proposal["at"], proposal["weekdays"]) == ("18:00", [0, 1, 2, 3, 4])
    assert (await client.get("/api/v1/goals")).json()["goals"] == []
