"""Each researcher's own rules: what it reads, what it may say, and what happens when it fails."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import harness_research
import pytest
from harness.market import DataMeta, Instrument, SyntheticProvider
from harness.tools import ToolResult
from harness_research import Reply, ResearchService, SampleNews, SqlRunStore, metadata
from harness_research.agents import SPECIALISTS
from harness_research.agents.base import READ_TOOLS, Desk
from harness_research.checkpoint import Findings
from harness_research.guard import gives_advice
from harness_research.types import Report, RunStatus
from research_tools import app_tools
from sqlalchemy.ext.asyncio import create_async_engine

SYMBOL = "ZELQORA"
PROMPTS = Path(harness_research.__file__).parent / "agents" / "prompts"
Said = Callable[[str], dict[str, Any]]


@dataclass
class Scripted:
    """``claim`` gives the fields of the one claim each researcher makes, ``verdict`` the review."""

    claim: Said = lambda source: {"side": "for", "confidence": "high"}
    verdict: Said = lambda _: {"verdict": "supported", "confidence": "high"}
    unknown: tuple[str, ...] = ()
    name: str = "scripted"

    async def complete(self, system: str, prompt: str) -> Reply:
        rows = [json.loads(line) for line in prompt.splitlines() if line.startswith("{")]
        if "You are the reviewer" in system:
            given = [{"claim": r["claim"], **self.verdict("")} for r in rows if "claim" in r]
            return Reply(json.dumps({"verdicts": given}))
        source = rows[0]["id"]
        claim = {"text": f"This rests on {source}.", "sources": [source], **self.claim(source)}
        return Reply(json.dumps({"claims": [claim], "unknown": self.unknown}))


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[SqlRunStore]:
    """SQLite by default. Set TEST_DATABASE_URL to run these on PostgreSQL."""
    url = os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'research.db'}")
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(metadata.drop_all)
    made = SqlRunStore(engine)
    await made.create_tables()
    yield made
    await engine.dispose()


async def report_on(
    store: SqlRunStore,
    model: Scripted | None,
    *,
    provider: SyntheticProvider | None = None,
    run_tool: Any = None,
    **options: Any,
) -> Report:
    registry = app_tools(provider)
    news = SampleNews(today=date(2026, 12, 22))
    research = ResearchService(store, run_tool or registry.run, news, model, **options)
    run, _ = await research.start(SYMBOL)
    assert await research.run_one("worker-1")
    done = await store.get(run.id)
    assert done and done.status is RunStatus.DONE and done.report
    return done.report


# --- what a report may say --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Buy ZELQORA.",
        "Strong buy on any dip.",
        "Investors should sell before the results.",
        "You can hold it for a year.",
        "We recommend adding to it.",
        "It is a clear buy.",
        "Now is the time to exit.",
        "The target price is ₹150.",
        "Keep a stop-loss at ₹90.",
        "There is a 70% chance of a rise.",
        "The probability of a fall is high.",
        "There is a four in five chance that it rises.",
        "A gain is 82 percent probable.",
        "We are 82% confident that it rises.",
        "Put 5% of your portfolio in it.",
    ],
)
async def test_advice_targets_odds_and_sizes_are_caught(text: str) -> None:
    assert gives_advice(text)


@pytest.mark.parametrize(
    "text",
    [
        "Foreign funds were net sellers this week.",
        "The company will buy a rival for ₹900 crore.",
        "Zelqora completed its buy-back.",
        "The stock could not hold its gains.",
        "It has a strong hold on the market for power grids.",
        "The board is likely to meet in January.",
        "Four out of five directors are independent.",
        "The falls came after a sell-off in IT stocks.",
        "It is 20.9% below its highest close.",
    ],
)
async def test_plain_facts_are_not_taken_for_advice(text: str) -> None:
    assert not gives_advice(text)


async def test_advice_is_left_out_without_repeating_it(store: SqlRunStore) -> None:
    def advise(source: str) -> dict[str, Any]:
        return {"text": "Buy it now."} if source.startswith("price") else {"side": "against"}

    model = Scripted(advise, unknown=("Whether it reaches ₹5,000.", "What the odds are."))
    report = await report_on(store, model)
    assert "price" not in {c.agent for c in report.claims}
    assert any("gave advice" in line for line in report.removed)
    stored = report.model_dump_json()
    assert "Buy it now" not in stored and "5,000" not in stored and "the odds" not in stored


async def test_a_report_with_nothing_against_the_stock_gets_its_falls(store: SqlRunStore) -> None:
    report = await report_on(store, Scripted())  # every researcher speaks for the stock
    added = [c for c in report.claims if c.side == "against"]
    assert added and all(c.agent == "risk" and c.sources == ["risk-1"] for c in added)
    assert all((c.note or "").startswith("Added by this app") for c in added)
    assert report.points_to_weigh[1].startswith(f"What speaks against {SYMBOL}: ")


async def test_without_a_model_rises_and_falls_take_their_side(store: SqlRunStore) -> None:
    report = await report_on(store, None)
    by_text = {c.text: c for c in report.claims}
    assert by_text["ZELQORA changed -4.8% over the past year, since 2025-12-09."].side == "against"
    assert by_text["ZELQORA changed +0.7% over the past month, since 2026-11-18."].side == "for"
    peers = next(c for c in report.claims if c.text.startswith("The median change"))
    assert peers.side == "neutral"
    beside = next(c for c in report.claims if " than that median by " in c.text)
    assert beside.side == ("for" if " better than " in beside.text else "against")
    # The same rise or fall never counts twice.
    assert all(c.side == "neutral" for c in report.claims if c.agent == "company" and c != beside)
    assert {c.side for c in report.claims if c.agent == "risk"} == {"against"}
    assert {c.confidence for c in report.claims if c.agent == "news"} == {"low"}
    assert report.prompts == []


# --- confidence only goes down ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "verdict", "confidence", "end"),
    [
        ("high", "supported", "high", "high"),
        ("low", "supported", "high", "low"),
        ("high", "supported", "low", "low"),
        ("high", "opinion", "high", "medium"),
        ("0.95", "supported", "high", "low"),
        ("very high", "supported", "high", "low"),
    ],
)
async def test_confidence_can_only_be_lowered(
    store: SqlRunStore, said: str, verdict: str, confidence: str, end: str
) -> None:
    model = Scripted(
        lambda _: {"side": "against", "confidence": said},
        lambda _: {"verdict": verdict, "confidence": confidence},
    )
    report = await report_on(store, model)
    weak = {"news", "forecast"}  # headlines, and a model that is not proven
    assert {c.confidence for c in report.claims if c.agent not in weak} == {end}
    assert {c.confidence for c in report.claims if c.agent in weak} == {"low"}


# --- one researcher fails ---------------------------------------------------------------------


async def test_a_slow_researcher_is_stopped_alone(store: SqlRunStore) -> None:
    async def slow(desk: Desk) -> Findings:
        await asyncio.sleep(30)
        return Findings()

    team = [
        replace(s, gather=slow, max_seconds=0.1) if s.name == "company" else s for s in SPECIALISTS
    ]
    report = await report_on(store, Scripted(), specialists=team)
    assert {c.agent for c in report.claims} == {s.name for s in SPECIALISTS} - {"company"}
    assert "Missing from this report: company." in report.points_to_weigh
    assert any("company researcher did not finish. It took longer" in w for w in report.warnings)


async def test_a_tool_that_breaks_costs_one_part_of_the_report(store: SqlRunStore) -> None:
    registry = app_tools()

    async def broken(name: str, arguments: dict[str, Any]) -> ToolResult:
        if name == "get_market_overview":
            raise OSError("secret-host refused")
        return await registry.run(name, arguments)

    report = await report_on(store, Scripted(), run_tool=broken)
    assert "Missing from this report: market." in report.points_to_weigh
    assert "secret-host" not in report.model_dump_json()


async def test_a_researcher_can_only_use_its_own_tools(store: SqlRunStore) -> None:
    async def overreach(desk: Desk) -> Findings:
        await desk.tool("get_market_overview", {})
        return Findings()

    team = [replace(s, gather=overreach) if s.name == "price" else s for s in SPECIALISTS]
    report = await report_on(store, Scripted(), specialists=team)
    assert any("price researcher did not finish" in w and "can't use" in w for w in report.warnings)
    assert all(s.tools and s.tools <= READ_TOOLS for s in SPECIALISTS)


# --- company and risk -------------------------------------------------------------------------


async def test_a_stock_with_no_sector_says_so(store: SqlRunStore) -> None:
    class NoSectors(SyntheticProvider):
        def instruments(self) -> list[Instrument]:
            return [Instrument(symbol=i.symbol, name="", sector="") for i in super().instruments()]

    report = await report_on(store, None, provider=NoSectors(end=date(2026, 12, 18)))
    # With no name there is no identity line, and with no sector nothing else to say.
    assert not [s for s in report.sources if s.id.startswith("company")]
    assert any(gap.startswith("The sector of ZELQORA") for gap in report.unknown)


async def test_unadjusted_prices_make_no_case_of_falls(store: SqlRunStore) -> None:
    class Unadjusted(SyntheticProvider):
        def meta(self) -> DataMeta:
            return super().meta().model_copy(update={"adjusted": False})

    report = await report_on(store, None, provider=Unadjusted(end=date(2026, 12, 18)))
    assert not {"company-2", "risk-1"} & {s.id for s in report.sources}
    assert any("falls of ZELQORA could not be worked out" in w for w in report.warnings)


# --- prompts are files with versions ----------------------------------------------------------

# To change a prompt, copy it to the next version and point its agent there. A stored report names
# the version it used, so the text behind that name must stay as it was.
PINNED = {
    "bear.v1": "6f779a7c7513e85b",  # pragma: allowlist secret
    "bull.v1": "5cdb2d6efa197d31",  # pragma: allowlist secret
    "debate.v1": "b666db0bda114592",  # pragma: allowlist secret
    "risk_review.v1": "7727cf5584ce109e",  # pragma: allowlist secret
    "company.v1": "9aa14544e6858024",  # pragma: allowlist secret
    "forecast.v1": "af3c3cf65c2bfea6",  # pragma: allowlist secret
    "market.v1": "80e4f073603c3a70",  # pragma: allowlist secret
    "news.v1": "d20321919965ddb5",  # pragma: allowlist secret
    "news.v2": "2edae051b0ea8ea0",  # pragma: allowlist secret
    "price.v1": "ababaeac540be8f1",  # pragma: allowlist secret
    "research.v1": "6e06eecbb0ee0859",  # pragma: allowlist secret
    "reviewer.v1": "f6b7e865144a0428",  # pragma: allowlist secret
    "risk.v1": "791c0dca15123799",  # pragma: allowlist secret
    "rules.v1": "ae5c5d804521f5db",  # pragma: allowlist secret
    "strategy.v1": "8f3499c0a6671cd7",  # pragma: allowlist secret
}
COMMITTEE = {"bull.v1", "bear.v1", "debate.v1", "risk_review.v1"}


async def test_a_prompt_file_never_changes_once_it_has_a_version() -> None:
    now = {f.stem: hashlib.sha256(f.read_bytes()).hexdigest()[:16] for f in PROMPTS.glob("*.txt")}
    assert now == PINNED


async def test_a_report_names_the_prompts_it_used(store: SqlRunStore) -> None:
    report = await report_on(store, Scripted())
    assert report.prompts == sorted(
        PINNED.keys() - {"news.v1"} - COMMITTEE
    )  # news.v2 took its place


async def test_a_report_stored_before_sides_were_kept_still_loads(store: SqlRunStore) -> None:
    old = (await report_on(store, Scripted())).model_dump(mode="json")
    for name in ("prompts", "unknown", "points_to_weigh"):
        del old[name]
    for claim in old["claims"]:
        del claim["side"], claim["confidence"]
    report = Report.model_validate(old)
    assert {(c.side, c.confidence) for c in report.claims} == {("neutral", "low")}
    assert report.points_to_weigh == []


# --- report quality ---------------------------------------------------------------------------


async def test_a_stock_with_no_real_name_gets_no_identity_line(store: SqlRunStore) -> None:
    class SymbolOnly(SyntheticProvider):
        def instruments(self) -> list[Instrument]:
            return [
                Instrument(symbol=i.symbol, name=i.symbol, sector="") for i in super().instruments()
            ]

    report = await report_on(store, None, provider=SymbolOnly(end=date(2026, 12, 18)))
    assert not any("ZELQORA is ZELQORA" in s.text for s in report.sources)
    assert not any(c.agent == "company" for c in report.claims)


async def test_news_about_the_whole_market_is_left_out(store: SqlRunStore) -> None:
    report = await report_on(store, None)
    titles = [s.title for s in report.sources if s.id.startswith("news-")]
    assert any("Zelqora" in t for t in titles)
    assert not any("Sensex" in t for t in titles)


async def test_headlines_are_never_findings(store: SqlRunStore) -> None:
    report = await report_on(store, None)
    headlines = [c for c in report.claims if all(i.startswith("news-") for i in c.sources)]
    assert headlines and all(c.side == "neutral" and c.opinion for c in headlines)
    assert not any(c.text in point for c in headlines for point in report.points_to_weigh)
