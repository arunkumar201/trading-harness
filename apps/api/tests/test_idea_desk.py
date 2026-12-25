"""The evening's brief: one for each session and organisation, researched, ranked, and never an
order."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from api_support import LAST_SESSION, PROVIDER, Client, Connect, ScriptedModel
from harness.calendar import IST
from harness_analysis.leads import Lead, LeadDay
from harness_api.billing import Meter
from harness_api.context import IDEA_DESK, Caller, acting_as
from harness_api.worker.jobs import all_jobs
from harness_api.worker.jobs.idea_desk import KIND, IdeaDesk, idea_desk
from harness_api.worker.queue import JobQueue, NewJob
from harness_api.worker.runner import Failed, NotYet, Run
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from test_ai import change
from test_organisations import BETA, two

IDEAS = "/api/v1/ideas"
EVENING = datetime(2026, 12, 18, 19, 0, tzinfo=IST)
NEXT_OPEN = datetime(2026, 12, 21, 9, 15, tzinfo=IST)


def lead(symbol: str, rank: int) -> Lead:
    return Lead(
        instrument_id=f"NSE:{symbol}",
        rank=rank,
        rules=("breakout",),
        reasons=("Closed over its 20-day high.",),
        against=("It has risen for five days.",),
        close=Decimal("100.50"),
        invalid_below=Decimal("95"),
    )


class Researcher(ScriptedModel):
    """Claims what its first source says: for ``liked``, and against every other stock."""

    max_output_tokens: int = 1500
    liked: str = ""

    def _generate(self, messages: list[BaseMessage], *_: Any, **__: Any) -> ChatResult:
        self.seen.append(messages)  # research works with a copy of the model that shares this list
        prompt = messages[-1].text
        if prompt.startswith("Claims:"):
            numbers = [int(n) for n in re.findall(r'^\{"claim": (\d+)', prompt, re.MULTILINE)]
            said: Any = {"verdicts": [{"claim": n, "verdict": "supported"} for n in numbers]}
        else:
            source = json.loads(
                next(line for line in prompt.splitlines() if line.startswith('{"id"'))
            )
            side = "for" if prompt.startswith(f"Stock: {self.liked}\n") else "against"
            claim = {"text": source["title"], "sources": [source["id"]], "side": side}
            said = {"claims": [claim | {"confidence": "high"}]}
        usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
        message = AIMessage(json.dumps(said), usage_metadata=cast("Any", usage))
        return ChatResult(generations=[ChatGeneration(message=message)])


class FakeRun:
    """What the queue keeps of a job between its runs."""

    def __init__(self, day: date) -> None:
        self.payload = {"day": day.isoformat()}
        self.progress: dict[str, Any] = {}

    async def save(self, progress: dict[str, Any]) -> None:
        self.progress = json.loads(json.dumps(progress))


async def symbols_of(client: Client) -> list[str]:
    rows = (await client.get("/api/v1/market/instruments")).json()["instruments"]
    return [row["symbol"] for row in rows]


async def save_leads(client: Client, count: int = 4, *, day: date = LAST_SESSION) -> list[str]:
    symbols = (await symbols_of(client))[:count]
    leads = tuple(lead(symbol, rank) for rank, symbol in enumerate(symbols, 1))
    assert await client.services.leads.save(LeadDay(day=day, synthetic=True, leads=leads))
    return symbols


async def work(
    client: Client, desk: IdeaDesk, organisation: str = "default", run: FakeRun | None = None
) -> dict[str, Any]:
    """The job again and again, as the queue does it, with a research worker beside it."""
    run = run or FakeRun(LAST_SESSION)
    for _ in range(20):
        try:
            with acting_as(Caller(organisation_id=organisation)):
                await desk.functions()[KIND](cast("Run", run))
            return run.progress
        except NotYet:
            while await client.services.research.service.run_one("test"):
                pass
    raise AssertionError("it never ended")


@asynccontextmanager
async def starting(connect: Connect, *args: Any, **options: Any) -> AsyncIterator[Client]:
    async with connect(*args, research_in_api=False, **options) as client:
        yield client


async def jobs(desk: IdeaDesk, now: datetime = EVENING) -> list[NewJob]:
    return list(await desk.plan(now))


async def test_each_session_gets_one_job_for_each_organisation(connect: Connect) -> None:
    async with two(connect) as (client, _):
        desk = idea_desk(client.services, lambda: EVENING)
        assert await jobs(desk) == []  # no leads yet
        await save_leads(client)
        found = await jobs(desk)
        assert {(job.organisation_id, job.key) for job in found} == {
            ("default", "ideas:sample:2026-12-18:default"),
            (BETA, f"ideas:sample:2026-12-18:{BETA}"),
        }
        assert await jobs(desk, NEXT_OPEN - timedelta(seconds=1))
        assert await jobs(desk, NEXT_OPEN) == []
        functions, plans = all_jobs(client.services, JobQueue(client.services.sessions))
        assert KIND in functions and any(
            getattr(p, "__qualname__", "") == "IdeaDesk.plan" for p in plans
        )


async def test_the_desk_can_be_turned_off(connect: Connect) -> None:
    async with starting(connect, idea_desk_stocks=0) as client:
        await save_leads(client)
        assert await jobs(idea_desk(client.services, lambda: EVENING)) == []
        assert (await client.get(IDEAS)).json()["stocks"] == 0


async def test_one_ranked_brief_a_session_and_no_order(connect: Connect) -> None:
    model = Researcher(steps=[], liked=PROVIDER.instruments()[1].symbol)
    async with starting(connect, model) as client:
        first, second, third, fourth = await save_leads(client)
        assert model.liked == second
        waiting = (await client.get(IDEAS)).json()
        assert (waiting["brief"], waiting["waiting_day"]) == (None, "2026-12-18")
        desk = idea_desk(client.services, lambda: EVENING)
        assert await work(client, desk) | {"runs": None, "since": None} == {
            "status": "saved",
            "stocks": 3,
            "researched": 3,
            "runs": None,
            "since": None,
        }

        view = (await client.get(IDEAS)).json()
        assert (view["synthetic"], view["stocks"], view["waiting_day"]) == (True, 3, None)
        brief = view["brief"]
        assert (brief["day"], brief["analysed"], brief["synthetic"]) == ("2026-12-18", True, True)
        # What the evidence says goes before the order of the rules.
        ideas = brief["ideas"]
        assert ideas[0]["symbol"] == second
        assert {idea["symbol"] for idea in ideas} == {first, second, third}
        assert [idea["rank"] for idea in ideas] == [1, 2, 3]
        assert {idea["symbol"]: idea["lead_rank"] for idea in ideas}[third] == 3
        leans = [idea["proven_for"] - idea["proven_against"] for idea in ideas]
        assert leans == sorted(leans, reverse=True)
        best = brief["ideas"][0]
        assert best["speaks_for"] and best["proven_for"] > best["proven_against"]
        assert best["speaks_against"]  # there is always a case against
        assert best["reasons"] == ["Closed over its 20-day high."] and best["unknown"]
        assert all(point["sources"] for point in best["speaks_for"])
        assert brief["ideas"][1]["speaks_against"]
        assert fourth not in json.dumps(brief)

        # A repeat makes no second brief and asks the model nothing.
        asked = len(model.seen)
        assert asked
        assert (await work(client, desk))["status"] == "there already"
        assert len(model.seen) == asked
        assert (await client.get(IDEAS, params={"day": "2026-12-18"})).json()["brief"] == brief
        assert (await client.get(IDEAS, params={"day": "2026-12-17"})).json()["brief"] is None

        # It only reads.
        assert (await client.get("/api/v1/paper/account")).json()["orders"] == []
        assert (await client.get("/api/v1/paper/drafts")).json()["drafts"] == []
        used = (await client.get("/api/v1/billing")).json()["usage"]
        meters = {one["meter"]: one["used"] for one in used}
        assert meters["research_runs"] == 3 and meters["ai_cost"] > 0
        (row,) = (await client.get("/api/v1/admin/ai-usage")).json()["rows"]
        assert (row["name"], row["feature"]) == ("Idea desk", "research")


async def test_without_a_model_it_keeps_the_facts(connect: Connect) -> None:
    async with starting(connect, idea_desk_stocks=1) as client:
        (symbol, *_) = await save_leads(client)
        await work(client, idea_desk(client.services, lambda: EVENING))
        brief = (await client.get(IDEAS)).json()["brief"]
        assert brief["analysed"] is False
        (idea,) = brief["ideas"]
        assert idea["symbol"] == symbol and idea["why_not"] is None
        assert idea["speaks_against"] and idea["facts"]
        assert any("No AI model" in note for note in idea["notes"])


async def test_a_day_without_leads_has_an_empty_brief(connect: Connect) -> None:
    async with starting(connect) as client:
        await save_leads(client, 0)
        assert (await work(client, idea_desk(client.services, lambda: EVENING)))["stocks"] == 0
        assert (await client.get(IDEAS)).json()["brief"]["ideas"] == []


async def test_a_used_up_budget_starts_nothing_and_says_so(connect: Connect) -> None:
    model = Researcher(steps=[])
    async with two(connect, model=model) as (client, other):
        await save_leads(client)
        with acting_as(Caller(organisation_id=BETA)):
            await client.services.billing.set_for_customer(limits={Meter.AI_COST: 0})
        desk = idea_desk(client.services, lambda: EVENING)
        assert (await work(client, desk, BETA))["researched"] == 0
        assert model.seen == []
        ideas = (await other.get(IDEAS)).json()["brief"]["ideas"]
        assert len(ideas) == 3 and all("budget" in idea["why_not"] for idea in ideas)
        assert ideas[0]["reasons"]  # what the rules said is still there
        # The other organisation has its own budget and its own brief.
        assert (await client.get(IDEAS)).json()["brief"] is None
        assert (await work(client, desk))["researched"] == 3
        assert (await client.get(IDEAS)).json()["brief"]["ideas"][0]["why_not"] is None


async def test_research_that_is_off_or_too_slow_does_not_hold_the_brief(connect: Connect) -> None:
    now = [EVENING]
    async with starting(connect) as client:
        await save_leads(client)
        desk = idea_desk(client.services, lambda: now[0])
        run = FakeRun(LAST_SESSION)
        with pytest.raises(NotYet), acting_as(Caller()):
            await desk.functions()[KIND](cast("Run", run))
        assert len(run.progress["runs"]) == 3
        now[0] += timedelta(hours=3)
        progress = await work(client, desk, run=run)
        assert progress["researched"] == 0
        assert "in time" in (await client.get(IDEAS)).json()["brief"]["ideas"][0]["why_not"]
        store = client.services.research.store
        states = {r.status.value for r in await store.list_recent(requested_by=IDEA_DESK)}
        assert states == {"cancelled"}

    async with starting(connect) as client:
        await save_leads(client, day=date(2026, 12, 17))
        await change(client, "ai_research", enabled=False)
        early = datetime(2026, 12, 17, 14, 0, tzinfo=UTC)
        run = FakeRun(date(2026, 12, 17))
        assert (await work(client, idea_desk(client.services, lambda: early), run=run))[
            "researched"
        ] == 0
        path = {"day": "2026-12-17"}
        (idea, *_) = (await client.get(IDEAS, params=path)).json()["brief"]["ideas"]
        assert "switched off" in idea["why_not"]


async def test_a_restart_does_not_research_twice(connect: Connect) -> None:
    async with starting(connect) as client:
        await save_leads(client)
        desk, run = idea_desk(client.services, lambda: EVENING), FakeRun(LAST_SESSION)
        for lost in (True, False):  # its worker died before it could write down the ids
            with pytest.raises(NotYet), acting_as(Caller()):
                await desk.functions()[KIND](cast("Run", run))
            if lost:
                run.progress = {}
        assert len(await client.services.research.store.list_recent(requested_by=IDEA_DESK)) == 3


async def test_a_day_that_has_no_list_fails(connect: Connect) -> None:
    async with starting(connect) as client:
        with pytest.raises(Failed), acting_as(Caller()):
            await idea_desk(client.services, lambda: EVENING).functions()[KIND](
                cast("Run", FakeRun(LAST_SESSION))
            )
