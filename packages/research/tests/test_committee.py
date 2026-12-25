"""The committee, the timeline and the app's own say over a run: caps, limits and the switch."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, ClassVar

import pytest
from harness.tools import ToolError
from harness_research import Limits, Reply, SqlRunStore
from harness_research.asked import read_permission
from harness_research.budget import LimitReached
from harness_research.committee import balance
from harness_research.types import Depth, ReportClaim, RunRecord, RunRules, RunStatus
from test_research import AGENTS, SYMBOL, TEAM, FakeModel, echo_first_source, service, store

pytestmark = pytest.mark.asyncio
__all__ = ["store"]  # a fixture

BULL, BEAR, RISK = "You are the bull", "You are the bear", "You are the risk reviewer"


def argue(system: str, rows: list[dict[str, Any]]) -> str:
    if BULL in system:
        return json.dumps(
            {
                "points": [
                    {"text": "The figures were checked.", "claims": [1]},
                    {"text": "It will reach ₹98,765.", "claims": [1]},  # a figure from nowhere
                    {"text": "Buy it now.", "claims": [1]},
                    {"text": "Everyone likes it.", "claims": [99]},  # cites nothing that stands
                ]
            }
        )
    if BEAR in system:
        heard = [row["point"] for row in rows if "point" in row]
        assert "bull-1" in heard
        return json.dumps(
            {"points": [{"text": "One source is thin.", "claims": [2], "answers": "bull-1"}]}
        )
    if RISK in system:
        assert any(row.get("source") == "risk-2" for row in rows)
        return json.dumps(
            {
                "risks": [{"text": "It moves a lot.", "sources": ["risk-2"]}],
                "unsettled": [{"text": "Whether one source is enough.", "claims": [1, 2]}],
                "invalidation": [{"text": "Newer figures.", "claims": [1]}],
                "balance": "leans_for",
            }
        )
    return echo_first_source(system, rows)


async def run(research: Any, depth: Depth = "committee") -> RunRecord:
    record, _ = await research.start(SYMBOL, "", depth)
    assert await research.run_one("w1")
    done = await research.store.get(record.id)
    assert done is not None
    return done  # type: ignore[no-any-return]


async def test_a_committee_argues_from_checked_claims_only(store: SqlRunStore) -> None:
    model = FakeModel(argue)
    record = await run(service(store, model))
    report = record.report
    assert record.status is RunStatus.DONE and report and report.debate
    debate = report.debate
    assert report.depth == "committee" and report.usage.model_calls == TEAM + 4
    assert [(p.id, p.side, p.answers) for p in debate.points] == [
        ("bull-1", "for", None),
        ("bear-1", "against", "bull-1"),
    ]
    known = {s.id for s in [*report.sources, *debate.sources]}
    lines = [*debate.points, *debate.risks, *debate.unsettled, *debate.invalidation]
    assert len(lines) == 5 and all(set(line.sources) <= known for line in lines)
    assert all(1 <= n <= len(report.claims) for line in lines for n in line.claims)
    assert debate.balance == "mixed"  # nothing proven speaks for it, whatever the reviewer says
    shown = " ".join(line.text for line in lines)
    assert "98,765" not in shown and "Buy it" not in shown
    assert not report.warnings or not any("committee" in w for w in report.warnings)


async def test_a_second_round_adds_two_turns(store: SqlRunStore) -> None:
    rules = RunRules(rounds=2)
    record = await run(service(store, FakeModel(argue), rules=lambda depth: rules))
    assert record.report and record.report.debate
    assert record.report.usage.model_calls == TEAM + 6
    assert [p.id for p in record.report.debate.points] == ["bull-1", "bear-1", "bull-2", "bear-2"]


async def test_a_debate_that_breaks_leaves_the_standard_report(store: SqlRunStore) -> None:
    def broken(system: str, rows: list[dict[str, Any]]) -> str:
        return "No." if BULL in system else argue(system, rows)

    record = await run(service(store, FakeModel(broken)))
    assert record.status is RunStatus.DONE and record.report and record.report.claims
    assert record.report.debate is None
    assert any("committee did not finish" in w for w in record.report.warnings)
    steps = {s.step: s.state for s in await store.steps(record.id)}
    assert steps["review"] == "done" and steps["bull"] == "failed" and "bear" not in steps


async def test_a_restarted_debate_repeats_no_turn(store: SqlRunStore) -> None:
    first = FakeModel(argue)
    original = first.complete

    async def die_at_the_bear(system: str, prompt: str) -> Reply:
        if BEAR in system:
            await asyncio.sleep(30)
        return await original(system, prompt)

    first.complete = die_at_the_bear  # type: ignore[method-assign]
    research = service(store, first, lease_seconds=0.3)
    record, _ = await research.start(SYMBOL, "", "committee")
    worker = asyncio.create_task(research.run_one("w1"))
    async with asyncio.timeout(5):
        # The store has no event to wait for.
        while not any(  # noqa: ASYNC110
            s.step == "bear" for s in await store.steps(record.id)
        ):
            await asyncio.sleep(0.02)
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)
    await asyncio.sleep(0.4)
    second = FakeModel(argue)
    assert await service(store, second).run_one("w2")
    assert [BEAR in s or RISK in s for s, _ in second.prompts] == [True, True]


async def test_the_timeline_says_how_each_step_went(store: SqlRunStore) -> None:
    record = await run(service(store, FakeModel()), "standard")
    steps = await store.steps(record.id)
    assert {s.step for s in steps} == AGENTS | {"review"}
    assert [s.state for s in steps if s.step == "price"] == ["working", "done"]
    assert steps[-1].step == "review" and steps[-1].detail == f"{TEAM} claims left"
    assert [s.id for s in await store.steps(record.id, after=steps[-2].id)] == [steps[-1].id]
    assert await store.add_step(record.id, "w1", "price", "working") is False  # the run is over


async def test_a_switch_that_goes_off_stops_the_run_and_the_queue(store: SqlRunStore) -> None:
    off: dict[str, str] = {}
    research = service(store, FakeModel(wait=30), closed=lambda depth: off.get("why"))
    record, _ = await research.start(SYMBOL)
    waiting, _ = await research.start("VAULTORA")
    worker = asyncio.create_task(research.run_one("w1"))
    await asyncio.sleep(0.2)
    off["why"] = "AI research is off."
    await asyncio.wait_for(worker, 3)
    ended = await store.get(record.id)
    assert ended and ended.status is RunStatus.CANCELLED and ended.error == "AI research is off."
    assert await research.run_one("w1") is False
    left = await store.get(waiting.id)
    assert left and left.status is RunStatus.QUEUED
    with pytest.raises(ToolError, match="off"):
        await research.start("NIMBRASK")


async def test_a_spending_limit_stops_the_calls_and_not_the_report(store: SqlRunStore) -> None:
    paying: ContextVar[str] = ContextVar("paying", default="")

    @contextmanager
    def paid_by(record: RunRecord) -> Iterator[None]:
        token = paying.set(record.id)
        yield
        paying.reset(token)

    class Limited(FakeModel):
        """The app's meter hangs on the model and refuses the call after the review."""

        payers: ClassVar[list[str]] = []

        async def complete(self, system: str, prompt: str) -> Reply:
            if len(self.payers) == TEAM + 1:
                raise LimitReached("the spending cap for today")
            self.payers.append(paying.get())
            return await super().complete(system, prompt)

    model = Limited(argue)
    record = await run(service(store, model, paid_by=paid_by))
    assert len(model.prompts) == TEAM + 1 and model.payers == [record.id] * (TEAM + 1)
    assert record.status is RunStatus.DONE and record.report
    # A refused call is not counted as one, and costs the run nothing.
    usage = record.report.usage
    assert (usage.model_calls, usage.input_tokens) == (TEAM + 1, 100 * (TEAM + 1))
    assert any("spending cap for today" in w for w in record.report.warnings)


async def test_one_person_cannot_use_up_the_places_of_another(store: SqlRunStore) -> None:
    who = ["ann"]
    rules = RunRules(limits=Limits(), max_active=1, max_per_day=5, max_active_all=2)
    research = service(store, None, rules=lambda depth: rules, requester=lambda: who[0])
    await research.start(SYMBOL)
    with pytest.raises(ToolError, match="already waiting"):
        await research.start("VAULTORA")
    who[0] = "ben"
    await research.start("VAULTORA")
    who[0] = "cat"
    with pytest.raises(ToolError, match="busy"):
        await research.start("NIMBRASK")


async def test_the_balance_never_leans_further_than_the_proven_claims() -> None:
    def claim(side: Any, opinion: bool = False) -> ReportClaim:
        return ReportClaim(text="x", sources=["a"], side=side, agent="price", opinion=opinion)

    assert balance("leans_for", [claim("for"), claim("against")]) == "leans_for"
    assert balance("leans_for", [claim("for"), claim("for", True)]) == "too_little"
    assert balance("strong buy", [claim("for"), claim("for")]) == "mixed"


async def test_the_chat_starts_a_committee_only_when_the_person_names_it() -> None:
    names = {SYMBOL: "Zelqora Systems"}
    wanted = {"symbol": SYMBOL, "depth": "committee"}
    with pytest.raises(ToolError, match="committee"):
        read_permission(f"research {SYMBOL}", names).take("start_research", wanted)
    read_permission(f"research {SYMBOL} with the committee", names).take("start_research", wanted)
