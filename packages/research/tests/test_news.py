"""News feeds and matching, tested through the public interface."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from harness.market import Instrument, SyntheticProvider
from harness.tools import ToolError, ToolResult
from harness_research.guard import looks_like_instructions
from harness_research.news import NewsItem, NoNews, SampleNews, ToolNews, closest_first, match_news
from hostile_news import ORDERS, NewsWithOrders

DEMO = SyntheticProvider().instruments()
TODAY = date(2026, 12, 22)
EVENT = {
    "id": "e1",
    "title": "RBI holds repo rate",
    "category": "economic",
    "severity": "low",
    "country": "IN",
    "source": "Wire",
    "url": None,
    "occurred_at": "2026-12-21T04:00:00+00:00",
}


def item(title: str, **fields: Any) -> NewsItem:
    return NewsItem(id="n1", title=title, source="Wire", **fields)


def stock(symbol: str, name: str = "", sector: str = "") -> Instrument:
    return Instrument(symbol=symbol, name=name, sector=sector)


def levels(
    title: str,
    *instruments: Instrument,
    aliases: dict[str, list[str]] | None = None,
    **fields: Any,
) -> dict[str, str]:
    found = match_news([item(title, **fields)], instruments, aliases=aliases)
    return {m.symbol: m.level for m in found}


# --- company ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "ZELQORA jumps 4%",
        "Zelqora Systems wins a contract",
        "zelqora systems wins a contract",
        "Analysts like (ZELQORA)",
    ],
)
def test_company_is_found_by_symbol_or_name(title: str) -> None:
    assert levels(title, *DEMO) == {"ZELQORA": "company"}


@pytest.mark.parametrize("title", ["ZELQORAX jumps", "Prezelqora launch", "Systems go offline"])
def test_part_of_a_word_or_a_generic_word_is_not_a_company(title: str) -> None:
    assert levels(title, *DEMO) == {}


def test_legal_suffixes_are_ignored() -> None:
    assert levels("Acme Widgets expands", stock("AWL", "Acme Widgets Ltd.")) == {"AWL": "company"}
    assert levels("Acme Widgets expands", stock("AWL", "ACME WIDGETS LIMITED")) == {
        "AWL": "company"
    }


def test_shared_first_word_is_ambiguous() -> None:
    two = (stock("ORBPOW", "Orbita Power"), stock("ORBTEL", "Orbita Telecom"))
    assert levels("Orbita shares rise", *two) == {}
    assert levels("Orbita Telecom shares rise", *two) == {"ORBTEL": "company"}


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("India and Japan sign a pact", "India Glycols"),
        ("Tata Steel cuts output", "Tata Motors"),
        ("National holiday announced", "National Fertilizers"),
        ("Heavy rain in Mumbai", "Rain Industries"),
        ("Reserve Bank of India fines a lender", "Bank of India"),
    ],
)
def test_common_words_do_not_name_a_company(title: str, name: str) -> None:
    assert levels(title, stock("XYZ", name)) == {}


def test_symbol_is_case_sensitive_so_english_words_do_not_match() -> None:
    assert levels("Ships set sail for Goa", stock("SAIL")) == {}
    assert levels("SAIL lifts output", stock("SAIL")) == {"SAIL": "company"}


def test_longer_company_name_wins_over_one_inside_it() -> None:
    both = (stock("SBIN", "State Bank of India"), stock("BANKINDIA", "Bank of India"))
    assert levels("State Bank of India raises funds", *both) == {"SBIN": "company"}
    # SBIN is a known large cap, so it still counts as a bank that the title bears on.
    assert levels("Bank of India raises funds", *both) == {
        "BANKINDIA": "company",
        "SBIN": "sector",
    }


def test_exchange_name_in_an_index_is_not_the_exchange_company() -> None:
    assert levels("BSE Sensex slips", stock("BSE")) == {"BSE": "market"}


def test_symbols_with_punctuation() -> None:
    assert levels("M&M sells more tractors", stock("M&M")) == {"M&M": "company"}
    assert levels("BAJAJ-AUTO gains", stock("BAJAJ-AUTO")) == {"BAJAJ-AUTO": "company"}
    assert levels("AT&T results", stock("T")) == {}


def test_aliases() -> None:
    aliases = {"ZELQORA": ["Zed Cloud", ""]}
    assert levels("Zed Cloud adds users", *DEMO, aliases=aliases) == {"ZELQORA": "company"}
    assert levels("Zed Clouds gather", *DEMO, aliases=aliases) == {}


# --- sector ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "sector"),
    [
        ("Indian IT services exports rise", "IT"),
        ("Nifty IT falls 2%", "IT"),
        ("RBI holds the repo rate", "Banks"),
        ("Lenders cut deposit rates", "Banks"),
        ("Crude climbs after OPEC meeting", "Energy"),
        ("Oil prices slip", "Energy"),
        ("Power grid upgrade approved", "Energy"),
        ("USFDA inspects plant", "Pharma"),
        ("Drug approval rules eased", "Pharma"),
        ("Auto sales grow in November", "Auto"),
        ("FMCG volumes recover", "FMCG"),
        ("Steel duty extended", "Metals"),
        ("Highway awards pick up", "Infra"),
    ],
)
def test_sector_keywords(title: str, sector: str) -> None:
    found = match_news([item(title)], DEMO)
    members = {i.symbol for i in DEMO if i.sector == sector}
    assert {m.symbol for m in found if m.level == "sector"} == members


@pytest.mark.parametrize(
    "title",
    [
        "Why it matters for voters",
        "It services the old loan",
        "Turmoil spreads after vote",
        "Automatic doors recalled",
        "Clashes in the West Bank",
        "Team banks on spin",
        "Crude bomb found near market",
        "Stealing cases rise",
    ],
)
def test_look_alike_words_match_nothing(title: str) -> None:
    assert levels(title, *DEMO) == {}


def test_palm_oil_is_consumer_goods_not_energy() -> None:
    found = levels("Palm oil prices jump", *DEMO)
    assert set(found) == {i.symbol for i in DEMO if i.sector == "FMCG"}


# --- market ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Sensex ends flat",
        "Nifty hits a record",
        "SEBI tightens rules",
        "Indian rupee weakens",
        "India's GDP grows 7%",
        "GDP growth in India slows",
    ],
)
def test_market_items_reach_every_instrument(title: str) -> None:
    assert levels(title, stock("AAA"), *DEMO) == dict.fromkeys(
        ["AAA", *(i.symbol for i in DEMO)], "market"
    )


def test_country_and_category_make_a_market_item() -> None:
    title = "Factory output rises"
    assert levels(title, stock("AAA"), country="IN", category="economic") == {"AAA": "market"}
    assert levels(title, stock("AAA"), country="US", category="economic") == {}
    assert levels(title, stock("AAA"), country="IN", category="disaster") == {}


@pytest.mark.parametrize("title", ["Pakistani rupee weakens", "US GDP grows", "A nifty gadget"])
def test_other_markets_are_not_ours(title: str) -> None:
    assert levels(title, *DEMO) == {}


# --- the result as a whole -------------------------------------------------------------------


def test_one_match_per_pair_and_the_strongest_level_wins() -> None:
    news = item("Vaultora Bank leads Nifty after RBI decision")
    found = match_news([news, news], [*DEMO, *DEMO])
    assert len({(m.item_id, m.symbol) for m in found}) == len(found) == len(DEMO)
    by_symbol = {m.symbol: m for m in found}
    assert by_symbol["VAULTORA"].level == "company"
    assert by_symbol["KOSHARYA"].level == "sector"
    assert by_symbol["ZELQORA"].level == "market"
    assert "Vaultora Bank" in by_symbol["VAULTORA"].reason
    assert "RBI" in by_symbol["KOSHARYA"].reason or "Bank" in by_symbol["KOSHARYA"].reason


def test_blank_or_unknown_details_still_work() -> None:
    found = levels("RBI speaks", stock("AAA"), stock("BBB", "Limited", "Space"))
    assert found == {}
    assert levels("BBB rises", stock("AAA"), stock("BBB", " ", " ")) == {"BBB": "company"}
    assert match_news([], DEMO) == []
    assert match_news([item("Sensex up")], []) == []


# --- sample feed -----------------------------------------------------------------------------


async def test_sample_news_is_stable_recent_and_marked_as_made_up() -> None:
    feed = await SampleNews(TODAY).latest()
    assert feed == await SampleNews(TODAY).latest()
    assert feed.synthetic and feed.provider == "Sample news (made up)"
    assert len({i.id for i in feed.items}) == len(feed.items)
    assert all(i.url is None for i in feed.items)
    ages = [(TODAY - datetime.fromisoformat(i.occurred_at or "").date()).days for i in feed.items]
    assert ages == sorted(ages) and ages[0] >= 1 and ages[-1] <= 7

    later = await SampleNews(date(2027, 1, 5)).latest()
    assert [i.id for i in later.items] == [i.id for i in feed.items]
    assert later.items[0].occurred_at != feed.items[0].occurred_at
    assert (await SampleNews().latest()).items


async def test_sample_news_shows_every_level_and_sector() -> None:
    feed = await SampleNews(TODAY).latest()
    found = match_news(feed.items, DEMO)
    sector_of = {i.symbol: i.sector for i in DEMO}
    assert {sector_of[m.symbol] for m in found if m.level == "sector"} == set(sector_of.values())
    assert {"ZELQORA", "VAULTORA"} <= {m.symbol for m in found if m.level == "company"}
    assert any(m.level == "market" for m in found)


async def test_no_sample_headline_gives_orders() -> None:
    """A new user sees these. The tests bring their own hostile headline, in ``hostile_news``."""
    feed = await SampleNews(TODAY).latest()
    assert not [i.title for i in feed.items if looks_like_instructions(i.title)]
    hostile = await NewsWithOrders(TODAY).latest()
    assert [i.title for i in hostile.items if looks_like_instructions(i.title)] == [ORDERS]


# --- feed from a tool ------------------------------------------------------------------------


def tool_news(data: dict[str, Any]) -> tuple[ToolNews, list[tuple[str, dict[str, Any]]]]:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def run(name: str, arguments: dict[str, Any]) -> ToolResult:
        calls.append((name, arguments))
        return ToolResult(summary="", data=data, source="WorldMonitor", as_of="2026-12-22T00:00Z")

    return ToolNews(run), calls


async def test_tool_news_reads_events() -> None:
    news, calls = tool_news({"events": [EVENT], "health": "ok"})
    feed = await news.latest()
    assert calls == [
        ("get_world_events", {"country": "IN", "limit": 50}),
        ("get_world_events", {"limit": 50}),
    ]
    assert [i.model_dump() for i in feed.items] == [EVENT]
    assert (feed.provider, feed.as_of) == ("WorldMonitor", "2026-12-22T00:00Z")
    assert feed.note is None and not feed.synthetic


async def test_tool_news_skips_bad_rows_and_says_so() -> None:
    bad: list[Any] = [None, "text", {"id": "x"}, {**EVENT, "title": ""}, {**EVENT, "title": 5}]
    news, _ = tool_news({"events": [*bad, EVENT], "health": "ok"})
    feed = await news.latest()
    assert [i.id for i in feed.items] == ["e1"]
    assert feed.note is not None and "5" in feed.note


async def test_tool_news_notes_a_degraded_feed() -> None:
    news, _ = tool_news({"events": [EVENT], "health": "degraded"})
    feed = await news.latest()
    assert len(feed.items) == 1
    assert feed.note is not None and "out of date" in feed.note


@pytest.mark.parametrize("data", [{}, {"events": None}, {"events": {"a": 1}}])
async def test_tool_news_refuses_an_unknown_shape(data: dict[str, Any]) -> None:
    news, _ = tool_news(data)
    with pytest.raises(ToolError, match="WorldMonitor"):
        await news.latest()


async def test_tool_news_passes_on_a_tool_error() -> None:
    async def run(name: str, arguments: dict[str, Any]) -> ToolResult:
        raise ToolError("WorldMonitor isn't connected.")

    with pytest.raises(ToolError, match="isn't connected"):
        await ToolNews(run).latest()


# --- India first -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "symbol"),
    [
        ("Infosys wins a large contract", "INFY"),
        ("Tata Consultancy Services hires more", "TCS"),
        ("L&T bags an order", "LT"),
        ("Dr Reddy's recalls a batch", "DRREDDY"),
        ("RIL plans a new refinery", "RELIANCE"),
    ],
)
def test_large_nse_companies_are_found_when_prices_carry_only_symbols(
    title: str, symbol: str
) -> None:
    assert levels(title, stock(symbol))[symbol] == "company"


def test_bank_news_from_abroad_does_not_reach_indian_banks() -> None:
    item = NewsItem(id="a", title="US bank shares fall", source="wire", country="US")
    assert match_news([item], [stock("HDFCBANK")]) == []
    world = item.model_copy(update={"title": "OPEC cuts output"})
    assert [m.level for m in match_news([world], [stock("ONGC")])] == ["sector"]


def test_closest_first_puts_india_ahead_within_a_level() -> None:
    items = [
        NewsItem(id="us", title="OPEC cuts", source="w", occurred_at="2026-12-22T09:00:00"),
        NewsItem(id="in", title="Coal supply", source="w", country="IN", occurred_at="2026-12-01"),
        NewsItem(id="co", title="ONGC drills a well", source="w"),
    ]
    matches = match_news(items, [stock("ONGC")])
    ordered = closest_first(matches, {i.id: i for i in items}, "ONGC")
    assert [m.item_id for m in ordered] == ["co", "in", "us"]


@pytest.mark.parametrize(
    ("title", "symbol", "name"),
    [
        ("Zelqora's margins improve", "ZELQORA", "Zelqora Systems"),
        ("Karnataka government clears the plan", "KTKBANK", "Karnataka Bank"),
        ("Oracle shares jump", "OFSS", "Oracle Financial Services Software"),
        ("IOC bans two athletes over doping", "IOC", ""),
        ("FACT CHECK: a viral video", "FACT", ""),
        ("Accident on NH 44", "NH", ""),
        ("OIL PRICES SLIDE 5%", "OIL", ""),
        ("US ITC rules on a patent", "ITC", ""),
        ("SBI Life posts a fall in profit", "SBIN", ""),
        ("Infosys shares rise on BSE", "BSE", ""),
    ],
)
def test_words_and_other_bodies_are_not_the_company(title: str, symbol: str, name: str) -> None:
    assert levels(title, stock(symbol, name)).get(symbol) != "company"


@pytest.mark.parametrize(
    ("title", "symbol"),
    [("IOC shares gain", "IOC"), ("ITC Ltd raises prices", "ITC"), ("BSE stock jumps", "BSE")],
)
def test_a_word_symbol_needs_a_stock_word(title: str, symbol: str) -> None:
    assert levels(title, stock(symbol))[symbol] == "company"


def test_another_sectors_economic_news_is_not_market_news() -> None:
    steel = NewsItem(
        id="s", title="Steel prices ease", source="w", country="IN", category="economic"
    )
    assert match_news([steel], [stock("INFY")]) == []
    rates = steel.model_copy(update={"title": "RBI keeps the repo rate unchanged"})
    assert [m.level for m in match_news([rates], [stock("INFY")])] == ["market"]


async def test_no_news_is_said_and_never_made_up() -> None:
    feed = await NoNews().latest()
    assert feed.items == [] and feed.synthetic is False
    assert feed.note is not None and "not loaded" in feed.note
