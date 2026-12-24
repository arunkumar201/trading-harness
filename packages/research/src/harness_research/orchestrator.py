"""One LangGraph graph: the researchers side by side, then the reviewer."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, TypedDict

from harness.tools import ToolError
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from harness_research.agents import SPECIALISTS
from harness_research.agents.base import Desk, Specialist, Work
from harness_research.agents.reviewer import Verdicts, judge, not_reviewed
from harness_research.budget import Budget, LimitReached
from harness_research.checkpoint import Findings, Journal, Review, RunTool
from harness_research.claims import check_claims, check_unknown, figures
from harness_research.model import Model
from harness_research.news import NewsSource
from harness_research.prompts import RESEARCH, REVIEWER, RULES, research_prompt, review_prompt
from harness_research.types import (
    Claim,
    Limits,
    Report,
    ReportClaim,
    RunRequest,
    Side,
    Source,
)

log = logging.getLogger("harness_research")

NO_MODEL = "facts only (no AI model)"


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
        if specialist.name in desk.journal.checkpoint.skip:
            return
        done = desk.journal.checkpoint.findings
        # A restarted run asks again where the model failed, unless the review is already in.
        before = done.get(specialist.name)
        if before and (not before.failed or desk.journal.checkpoint.review is not None):
            return
        findings = Findings()
        limit = asyncio.timeout(specialist.max_seconds)
        try:
            async with limit:
                findings = await specialist.gather(replace(desk, allowed=specialist.tools))
                if findings.sources:
                    await self._ask(specialist, request, desk, findings)
        except ToolError as error:
            findings.failed = str(error)
        except LimitReached as reached:
            findings.failed = f"Stopped at {reached}."
        except TimeoutError:
            if not limit.expired():
                raise
            findings.failed = f"It took longer than {specialist.max_seconds:g} seconds."
        except (KeyError, ValueError, TypeError):
            log.exception("research_gather_failed", extra={"agent": specialist.name})
            findings.failed = "The data came back in a form this app can't read."
        done[specialist.name] = findings
        await desk.journal.save()

    async def _ask(
        self, specialist: Specialist, request: RunRequest, desk: Desk, findings: Findings
    ) -> None:
        if self._model is None:
            findings.claims = _facts(specialist.name, request.symbol, findings.sources)
            return
        system, prompt = research_prompt(
            specialist.prompt,
            specialist.max_claims,
            request.symbol,
            request.question,
            findings.sources,
        )
        findings.prompts = [specialist.prompt, RESEARCH, RULES]
        try:
            work = parse_json(await self._complete(desk, system, prompt), Work)
        except LimitReached as limit:
            findings.failed = f"Stopped at {limit}."
        except _ModelFailed:
            findings.failed = "The AI model could not be reached."
        except ValueError:
            findings.failed = "The AI model's reply could not be read."
        else:
            findings.claims = work.claims[: specialist.max_claims]
            findings.unknown += check_unknown(work.unknown, findings.sources)

    async def _complete(self, desk: Desk, system: str, prompt: str) -> str:
        assert self._model is not None  # noqa: S101 (callers check)
        estimate = desk.budget.before_model(len(system) + len(prompt))
        await desk.journal.save()
        try:
            reply = await self._model.complete(system, prompt)
        except LimitReached:  # the app's own budget, which refused the call before it was made
            raise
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
            review.prompts = [REVIEWER, RULES]
            try:
                reply = await self._complete(desk, system, prompt)
                review.claims, rejected = judge(claims, parse_json(reply, Verdicts))
                review.removed += rejected
            except (LimitReached, _ModelFailed, ValueError):  # unreviewed claims are opinions
                review.claims = [not_reviewed(c) for c in claims]
                review.warnings.append(
                    "The reviewer could not check these claims, so treat them as opinions."
                )
        checkpoint.review = review
        await desk.journal.save()


def _facts(agent: str, symbol: str, sources: Sequence[Source]) -> list[Claim]:
    """What the sources say line by line, for a run with no model to read them.

    A rise or fall of the stock itself takes a side, and so does a lead over its peers or a lag
    behind them. What another stock or a sector did doesn't.
    """
    claims = []
    for source in sources:
        lines = source.text.splitlines()
        if source.id.startswith("news-"):
            # A headline stands as its own words, then what our rules link it to.
            said = [source.title, *lines[1:]]
            claims += [Claim(text=text, sources=[source.id]) for text in said]
            continue
        for line in lines:
            signs = {f.sign for f in figures(line) if f.kind == "percent"}
            side: Side = "neutral"
            if agent == "news":
                pass  # what a company told the exchange is its own words, so it takes no side
            elif agent == "company":
                # Beside its peers is what counts here. The price researcher has the change itself.
                side = (
                    "for"
                    if " did better than that median" in line
                    else "against"
                    if " did worse than that median" in line
                    else "neutral"
                )
            elif agent == "risk" or (line.startswith(symbol) and signs == {-1}):
                side = "against"
            elif line.startswith(symbol) and signs == {1}:
                side = "for"
            claims.append(Claim(text=line, sources=[source.id], side=side, confidence="high"))
    return claims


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


def _headline_only(claim: ReportClaim) -> bool:
    return all(i.startswith("news-") for i in claim.sources)


def _case_against(symbol: str, findings: dict[str, Findings]) -> list[ReportClaim]:
    """The falls worked out from prices, for a report that has no other claim against the stock."""
    risk = findings.get("risk")
    if risk is None:
        return []
    note = "Added by this app, because no researcher's claim against the stock was left."
    return [
        ReportClaim(**claim.model_dump(), agent="risk", note=note)
        for claim in _facts("risk", symbol, risk.sources)
    ]


def _points(
    symbol: str, claims: Sequence[ReportClaim], missing: Sequence[str], unknown: Sequence[str]
) -> list[str]:
    """What a person has to weigh. It repeats the surest claim on each side and picks neither."""
    order = ("high", "medium", "low")
    claims = [c for c in claims if not _headline_only(c)]
    points = []
    for side, gap in (
        ("for", f"Nothing found here speaks for {symbol}."),
        (
            "against",
            f"Nothing found here speaks against {symbol}. That is a gap in this report, "
            "not a good sign.",
        ),
    ):
        mine = [c for c in claims if c.side == side]
        best = min(mine, key=lambda c: (c.opinion, order.index(c.confidence)), default=None)
        points.append(f"What speaks {side} {symbol}: {best.text}" if best else gap)
    if missing:
        points.append(f"Missing from this report: {', '.join(missing)}.")
    return points + [f"Not known: {gap}" for gap in unknown]


def build_report(
    run_id: str, request: RunRequest, journal: Journal, expected: Sequence[str]
) -> Report:
    """A report from whatever the checkpoint holds, complete or cut short.

    ``expected`` names the researchers, so one that never finished is said to be missing.
    """
    checkpoint = journal.checkpoint
    claims, sources, removed = gathered(checkpoint.findings)
    warnings = []
    unknown: list[str] = []
    prompts = set(checkpoint.review.prompts if checkpoint.review else [])
    if checkpoint.skip:
        warnings.append(f"Left out of this run, as you chose: {', '.join(checkpoint.skip)}.")
    missing = sorted(set(expected) - set(checkpoint.findings) - set(checkpoint.skip))
    for name in missing:
        warnings.append(f"The {name} researcher did not finish.")
    for name in sorted(checkpoint.findings):
        work = checkpoint.findings[name]
        warnings += work.warnings
        unknown += work.unknown
        prompts.update(work.prompts)
        if work.failed:
            missing.append(name)
            warnings.append(f"The {name} researcher did not finish. {work.failed}")
    if checkpoint.review is not None:
        claims, removed = checkpoint.review.claims, checkpoint.review.removed
        warnings += checkpoint.review.warnings
    else:
        claims = [not_reviewed(c) for c in claims]
    if checkpoint.model == NO_MODEL:
        warnings.insert(
            0, "No AI model is connected, so this lists what was found without analysing it."
        )
    # A headline is what a publisher said. No reviewer can turn it into a fact.
    headline = "Rests on headlines only, which are not checked facts."
    claims = [
        # A reviewer's own note says more, so it stays. It takes no side: it is not a finding.
        c.model_copy(
            update={
                "opinion": True,
                "note": c.note or headline,
                "confidence": "low",
                "side": "neutral",
            }
        )
        if _headline_only(c)
        else c
        for c in claims
    ]
    if claims and not any(c.side == "against" for c in claims):
        claims += _case_against(request.symbol, checkpoint.findings)
    unknown = list(dict.fromkeys(unknown))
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
        prompts=sorted(prompts),
        unknown=unknown,
        points_to_weigh=_points(request.symbol, claims, missing, unknown) if claims else [],
    )
