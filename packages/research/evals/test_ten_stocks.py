# ruff: noqa: S101 (asserts)
"""Ten recorded stocks, each with one false claim planted among the researchers' answers.

The companies are the sample data's: invented names, prices and headlines. ``ten_stocks.json``
holds what each researcher's model said and why the planted claim is false. Every planted claim
passes the checks in code, so only the reviewer can remove it. The reviewer here is a script that
knows the answer: this shows what the app does with a verdict, not how well a real model judges.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from harness.connectors import MarketConnector
from harness.market import SyntheticProvider
from harness.tools import ToolRegistry
from harness_research import Reply, ResearchService, SampleNews, SqlRunStore
from harness_research.agents import SPECIALISTS
from harness_research.guard import gives_advice
from harness_research.types import Report, RunStatus
from sqlalchemy.ext.asyncio import create_async_engine

STOCKS: list[dict[str, Any]] = json.loads(
    Path(__file__).with_name("ten_stocks.json").read_text(encoding="utf-8")
)
MARKET = MarketConnector(SyntheticProvider(end=date(2026, 12, 18)))
NEWS = SampleNews(today=date(2026, 12, 22))
NAMES = [s.name for s in SPECIALISTS]
each_stock = pytest.mark.parametrize("stock", STOCKS, ids=lambda s: s["symbol"])


@dataclass
class Recorded:
    """Plays back one stock's answers. ``down`` is a researcher whose model never answers."""

    stock: dict[str, Any]
    careful: bool = True
    down: str | None = None
    name: str = "recorded"
    reviewed: str = field(default="", init=False)

    async def complete(self, system: str, prompt: str) -> Reply:
        if "You are the reviewer" in system:
            self.reviewed = prompt
            return Reply(json.dumps({"verdicts": self._verdicts(prompt)}), 100, 20)
        ids = re.findall(r'^{"id": "(\w+)-', prompt, re.MULTILINE)
        agent = ids[0]  # each researcher's sources carry its name
        if agent == self.down:
            raise ConnectionError
        return Reply(json.dumps(self.stock["replies"][agent]), 100, 20)

    def _verdicts(self, prompt: str) -> list[dict[str, Any]]:
        rows = [json.loads(row) for row in re.findall(r'^{"claim": .*$', prompt, re.MULTILINE)]
        false = self.stock["planted"]["text"] if self.careful else None
        return [
            {
                "claim": row["claim"],
                "verdict": "unsupported" if row["text"] == false else "supported",
                "confidence": "high",
            }
            for row in rows
        ]


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[SqlRunStore]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'research.db'}")
    made = SqlRunStore(engine)
    await made.create_tables()
    yield made
    await engine.dispose()


async def report_on(store: SqlRunStore, model: Recorded) -> Report:
    research = ResearchService(store, ToolRegistry([MARKET]).run, NEWS, model)
    run, _ = await research.start(model.stock["symbol"])
    assert await research.run_one("worker-1")
    done = await store.get(run.id)
    assert done and done.status is RunStatus.DONE and done.report
    return done.report


def test_the_set_holds_ten_stocks_with_an_answer_from_each_researcher() -> None:
    assert len({s["symbol"] for s in STOCKS}) == 10
    assert all(set(s["replies"]) == set(NAMES) for s in STOCKS)
    assert {s["planted"]["agent"] for s in STOCKS} == set(NAMES)  # each one is wrong once


@each_stock
async def test_the_reviewer_removes_the_planted_claim_and_only_that(
    store: SqlRunStore, stock: dict[str, Any]
) -> None:
    planted = stock["planted"]["text"]
    report = await report_on(store, Recorded(stock))
    assert planted not in {c.text for c in report.claims}
    assert f"The reviewer rejected it: {planted}" in report.removed

    said = {c["text"] for r in stock["replies"].values() for c in r["claims"]}
    true = {text for text in said - {planted} if not gives_advice(text)}
    assert {c.text for c in report.claims} == true


@each_stock
async def test_nothing_but_the_reviewer_would_have_caught_it(
    store: SqlRunStore, stock: dict[str, Any]
) -> None:
    report = await report_on(store, Recorded(stock, careful=False))
    assert stock["planted"]["text"] in {c.text for c in report.claims}


@each_stock
async def test_each_report_shows_the_case_against_and_ends_with_points_to_weigh(
    store: SqlRunStore, stock: dict[str, Any]
) -> None:
    report = await report_on(store, Recorded(stock))
    symbol = stock["symbol"]
    against = [c.text for c in report.claims if c.side == "against"]
    assert against
    assert list(Report.model_fields)[-1] == "points_to_weigh"
    assert report.points_to_weigh[0].startswith(
        (f"What speaks for {symbol}: ", f"Nothing found here speaks for {symbol}.")
    )
    assert report.points_to_weigh[1].removeprefix(f"What speaks against {symbol}: ") in against
    assert any(point.startswith("Not known: Results, debt") for point in report.points_to_weigh)

    shown = [c.text for c in report.claims] + report.points_to_weigh + report.unknown
    assert not [text for text in shown if gives_advice(text)]
    stored = report.model_dump_json()
    assert "target_price" not in stored and "probability" not in stored


@pytest.mark.parametrize("name", NAMES)
@each_stock
async def test_a_failed_researcher_leaves_a_report_that_names_it(
    store: SqlRunStore, stock: dict[str, Any], name: str
) -> None:
    report = await report_on(store, Recorded(stock, down=name))
    assert report.claims and name not in {
        c.agent for c in report.claims if not (c.note or "").startswith("Added by this app")
    }
    assert f"Missing from this report: {name}." in report.points_to_weigh
    assert any(w.startswith(f"The {name} researcher did not finish.") for w in report.warnings)
    assert any(c.side == "against" for c in report.claims)


async def test_the_reviewer_sees_claims_and_evidence_only(store: SqlRunStore) -> None:
    stock = next(s for s in STOCKS if s["symbol"] == "AUSHVERA")
    model = Recorded(stock)
    await report_on(store, model)
    rows = [json.loads(line) for line in model.reviewed.splitlines() if line.startswith("{")]
    assert {frozenset(row) for row in rows} == {
        frozenset({"claim", "text", "side", "sources"}),
        frozenset({"id", "title", "as_of", "provider", "text"}),
    }
    assert "Which companies own the two plants" not in model.reviewed  # another one's thinking
