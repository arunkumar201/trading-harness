"""One LangGraph graph: the researchers side by side, then the reviewer."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from harness.tools import ToolError
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from harness_research.budget import Budget, LimitReached
from harness_research.checkpoint import Findings, Journal, Review, RunTool
from harness_research.claims import check_claims
from harness_research.guard import looks_like_instructions, strip_links
from harness_research.model import Model
from harness_research.news import NewsSource
from harness_research.prompts import research_prompt, review_prompt
from harness_research.specialists import SPECIALISTS, Desk, Specialist
from harness_research.types import (
    Claim,
    Limits,
    Report,
    ReportClaim,
    RunRequest,
    Source,
)

log = logging.getLogger("harness_research")

NO_MODEL = "facts only (no AI model)"
MAX_CLAIMS = 5


class _Claims(BaseModel):
    claims: list[Claim]


class _Verdict(BaseModel):
    claim: int
    verdict: Literal["supported", "opinion", "unsupported"]
    reason: str = ""


class _Verdicts(BaseModel):
    verdicts: list[_Verdict]


class _ModelFailed(Exception):
    pass


class _State(TypedDict):
    pass


def parse_json[T: BaseModel](text: str, shape: type[T]) -> T:
    """The JSON object in a model's reply, which may sit inside a code fence."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the reply")
    return shape.model_validate(json.loads(text[start : end + 1]))


class Orchestrator:
    def __init__(
        self,
        run_tool: RunTool,
        news: NewsSource,
        model: Model | None,
        limits: Limits,
        specialists: Sequence[Specialist] = SPECIALISTS,
    ) -> None:
        self._run_tool = run_tool
        self._news = news
        self._model = model
        self.limits = limits
        self._specialists = tuple(specialists)

    async def run(self, request: RunRequest, journal: Journal) -> None:
        """Fill the journal's checkpoint. Work already in it is not done again."""
        desk = Desk(
            symbol=request.symbol,
            run_tool=self._run_tool,
            news_source=self._news,
            journal=journal,
            budget=Budget(self.limits, journal.checkpoint.usage),
            _news_lock=asyncio.Lock(),
        )
        journal.checkpoint.model = self._model.name if self._model else NO_MODEL
        graph = StateGraph(_State)

        def node(specialist: Specialist) -> Any:
            async def work(state: _State) -> dict[str, Any]:
                await self._research(specialist, request, desk)
                return {}

            return work

        async def review(state: _State) -> dict[str, Any]:
            await self._review(desk)
            return {}

        graph.add_node("review", review)
        for specialist in self._specialists:
            graph.add_node(specialist.name, node(specialist))
            graph.add_edge(START, specialist.name)
        graph.add_edge([s.name for s in self._specialists], "review")
        graph.add_edge("review", END)
        await graph.compile().ainvoke(_State())

    async def _research(self, specialist: Specialist, request: RunRequest, desk: Desk) -> None:
        done = desk.journal.checkpoint.findings
        # A restarted run asks again where the model failed, unless the review is already in.
        before = done.get(specialist.name)
        if before and (not before.failed or desk.journal.checkpoint.review is not None):
            return
        try:
            findings = await specialist.gather(desk)
        except ToolError as error:
            findings = Findings(failed=str(error))
        except LimitReached as limit:
            findings = Findings(failed=f"Stopped at {limit}.")
        except (KeyError, ValueError, TypeError):
            log.exception("research_gather_failed", extra={"agent": specialist.name})
            findings = Findings(failed="The data came back in a form this app can't read.")
        if findings.sources:
            await self._ask(specialist, request, desk, findings)
        done[specialist.name] = findings
        await desk.journal.save()

    async def _ask(
        self, specialist: Specialist, request: RunRequest, desk: Desk, findings: Findings
    ) -> None:
        if self._model is None:
            findings.claims = [
                Claim(text=line, sources=[source.id])
                for source in findings.sources
                for line in _facts(source)
            ]
            return
        system, prompt = research_prompt(
            specialist.brief, request.symbol, request.question, findings.sources
        )
        try:
            reply = await self._complete(desk, system, prompt)
            findings.claims = parse_json(reply, _Claims).claims[:MAX_CLAIMS]
        except LimitReached as limit:
            findings.failed = f"Stopped at {limit}."
        except _ModelFailed:
            findings.failed = "The AI model could not be reached."
        except ValueError:
            findings.failed = "The AI model's reply could not be read."

    async def _complete(self, desk: Desk, system: str, prompt: str) -> str:
        assert self._model is not None  # noqa: S101 (callers check)
        estimate = desk.budget.before_model(len(system) + len(prompt))
        await desk.journal.save()
        try:
            reply = await self._model.complete(system, prompt)
        except Exception as error:  # whatever the provider raises
            log.exception("research_model_failed")
            raise _ModelFailed from error
        desk.budget.after_model(estimate, reply.input_tokens, reply.output_tokens)
        await desk.journal.save()
        return reply.text

    async def _review(self, desk: Desk) -> None:
        checkpoint = desk.journal.checkpoint
        if checkpoint.review is not None:
            return
        claims, sources, removed = gathered(checkpoint.findings)
        review = Review(claims=claims, removed=removed)
        if claims and self._model is not None:
            system, prompt = review_prompt(claims, list(sources.values()))
            try:
                reply = await self._complete(desk, system, prompt)
                review.claims, rejected = _judge(claims, parse_json(reply, _Verdicts))
                review.removed += rejected
            except (LimitReached, _ModelFailed, ValueError):  # unreviewed claims are opinions
                review.claims = [
                    c.model_copy(update={"opinion": True, "note": "Not reviewed."}) for c in claims
                ]
                review.warnings.append(
                    "The reviewer could not check these claims, so treat them as opinions."
                )
        checkpoint.review = review
        await desk.journal.save()


def _facts(source: Source) -> list[str]:
    lines = source.text.splitlines()
    # A headline stands as its own words, then what our rules link it to.
    return [source.title, *lines[1:]] if source.id.startswith("news-") else lines


def gathered(
    findings: dict[str, Findings],
) -> tuple[list[ReportClaim], dict[str, Source], list[str]]:
    """Every researcher's claims that pass the code checks, with the sources they can cite."""
    claims: list[ReportClaim] = []
    sources: dict[str, Source] = {}
    removed: list[str] = []
    for name in sorted(findings):
        work = findings[name]
        own = {s.id: s for s in work.sources}
        kept, dropped = check_claims(work.claims, own)
        claims += [ReportClaim(**c.model_dump(), agent=name) for c in kept]
        sources |= own
        removed += dropped
    return claims, sources, removed


def _judge(claims: list[ReportClaim], verdicts: _Verdicts) -> tuple[list[ReportClaim], list[str]]:
    """The reviewer can lower or drop a claim. It can't add or reword one."""
    strictness = {"supported": 0, "opinion": 1, "unsupported": 2}
    by_number: dict[int, _Verdict] = {}
    for given in sorted(verdicts.verdicts, key=lambda v: strictness[v.verdict]):
        by_number[given.claim] = given  # the strictest verdict on a claim is the one that stands
    kept, removed = [], []
    for number, claim in enumerate(claims, 1):
        verdict = by_number.get(number)
        if verdict is None:
            kept.append(claim.model_copy(update={"opinion": True, "note": "Not reviewed."}))
        elif verdict.verdict == "unsupported":
            removed.append(f"The reviewer rejected it: {claim.text}")
        else:
            opinion = verdict.verdict == "opinion"
            note = None
            if opinion and not looks_like_instructions(verdict.reason):
                note = strip_links(verdict.reason)[:200]
            kept.append(claim.model_copy(update={"opinion": opinion, "note": note}))
    return kept, removed


def build_report(
    run_id: str, request: RunRequest, journal: Journal, expected: Sequence[str]
) -> Report:
    """A report from whatever the checkpoint holds, complete or cut short.

    ``expected`` names the researchers, so one that never finished is said to be missing.
    """
    checkpoint = journal.checkpoint
    claims, sources, removed = gathered(checkpoint.findings)
    warnings = []
    for name in sorted(set(expected) - set(checkpoint.findings)):
        warnings.append(f"The {name} researcher did not finish.")
    for name in sorted(checkpoint.findings):
        work = checkpoint.findings[name]
        warnings += work.warnings
        if work.failed:
            warnings.append(f"The {name} researcher did not finish. {work.failed}")
    if checkpoint.review is not None:
        claims, removed = checkpoint.review.claims, checkpoint.review.removed
        warnings += checkpoint.review.warnings
    else:
        claims = [c.model_copy(update={"opinion": True, "note": "Not reviewed."}) for c in claims]
    if checkpoint.model == NO_MODEL:
        warnings.insert(
            0, "No AI model is connected, so this lists what was found without analysing it."
        )
    # A headline is what a publisher said. No reviewer can turn it into a fact.
    headline = {"opinion": True, "note": "Rests on headlines only, which are not checked facts."}
    claims = [
        # A reviewer's own note says more, so it stays.
        c.model_copy(update=headline)
        if c.note is None and all(i.startswith("news-") for i in c.sources)
        else c
        for c in claims
    ]
    cited = {i for c in claims for i in c.sources}
    used = [s for i, s in sources.items() if i in cited]
    synthetic = any(s.synthetic for s in used)
    if synthetic:
        warnings.insert(0, "Some sources are made-up sample data, not real market information.")
    return Report(
        run_id=run_id,
        symbol=request.symbol,
        question=request.question,
        created_at=datetime.now(UTC),
        model=checkpoint.model,
        claims=claims,
        sources=used,
        removed=removed,
        warnings=list(dict.fromkeys(warnings)),
        synthetic=synthetic,
        usage=checkpoint.usage,
    )
