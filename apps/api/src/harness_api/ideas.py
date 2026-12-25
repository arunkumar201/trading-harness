"""The brief of each evening: the top leads, researched and put in order. One for each session and
organisation, saved once.

The worker writes it (``worker.jobs.idea_desk``). An AI model may have written the points, so their
words are text to show and nothing more. Fixed rules make the order: see ``ranked``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from harness_analysis.leads import Lead, Source
from harness_research import Report
from harness_research.types import ReportClaim, Side
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from harness_api.db import IdeaBriefRow, Sessions
from harness_api.schemas import Idea, IdeaBrief, IdeaPoint
from harness_api.tenancy import current_organisation

_MOST_POINTS = 4
_MOST_NOTES = 5
_TITLE = 1000
_URL = 500


class IdeaStore:
    """The briefs of the caller's organisation."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def save(self, brief: IdeaBrief) -> bool:
        """False when this session has one: the first stands."""
        row = {
            "organisation_id": current_organisation(),
            "day": brief.day,
            "is_sample": brief.synthetic,
            "made_at": brief.made_at,
            "payload": brief.model_dump_json(),
        }
        try:
            async with self._sessions.begin() as session:
                await session.execute(insert(IdeaBriefRow).values(row))
        except IntegrityError:
            return False
        return True

    async def read(self, synthetic: bool, day: date | None = None) -> IdeaBrief | None:
        """That of ``day``, or the newest one."""
        query = select(IdeaBriefRow.payload).where(IdeaBriefRow.is_sample == synthetic)
        if day is not None:
            query = query.where(IdeaBriefRow.day == day)
        async with self._sessions() as session:
            found = await session.scalar(query.order_by(IdeaBriefRow.day.desc()).limit(1))
        return None if found is None else IdeaBrief.model_validate_json(found)


def make_idea(lead: Lead, name: str, report: Report | None, why_not: str | None = None) -> Idea:
    """What the rules said of the stock and what its research found. Not ranked yet."""
    claims = report.claims if report is not None else []
    cited = {source.id: source for source in report.sources} if report is not None else {}

    def point(claim: ReportClaim) -> IdeaPoint:
        sources = [cited[i] for i in claim.sources if i in cited]
        return IdeaPoint(
            text=claim.text,
            opinion=claim.opinion,
            synthetic=any(source.synthetic for source in sources),
            sources=[
                Source(
                    title=source.title[:_TITLE] or "Untitled",
                    url=source.url if _is_link(source.url) else None,
                )
                for source in sources
            ],
        )

    def side(which: Side) -> list[IdeaPoint]:
        """The surest first."""
        order = ("high", "medium", "low")
        mine = [c for c in claims if c.side == which]
        mine.sort(key=lambda c: (c.opinion, order.index(c.confidence)))
        return [point(claim) for claim in mine[:_MOST_POINTS]]

    def proven(which: Side) -> int:
        return sum(c.side == which and not c.opinion for c in claims)

    return Idea(
        rank=lead.rank,
        lead_rank=lead.rank,
        instrument_id=lead.instrument_id,
        symbol=lead.instrument_id.partition(":")[2],
        name=name,
        close=lead.close,
        invalid_below=lead.invalid_below,
        reasons=list(lead.reasons),
        against=list(lead.against),
        why_not=why_not,
        proven_for=proven("for"),
        proven_against=proven("against"),
        speaks_for=side("for"),
        speaks_against=side("against"),
        facts=side("neutral"),
        unknown=report.unknown[:_MOST_NOTES] if report is not None else [],
        notes=report.warnings[:_MOST_NOTES] if report is not None else [],
        synthetic=report is not None and report.synthetic,
    )


def ranked(ideas: Sequence[Idea]) -> list[Idea]:
    """Researched ones first, then by how many more proven points speak for a stock than against it.

    The order of the leads decides a tie, and so it does wherever no AI model judged the facts.
    """
    best = sorted(
        ideas,
        key=lambda i: (i.why_not is not None, i.proven_against - i.proven_for, i.lead_rank),
    )
    return [idea.model_copy(update={"rank": rank}) for rank, idea in enumerate(best, 1)]


def _is_link(url: str | None) -> bool:
    return url is not None and url.startswith("https://") and len(url) <= _URL
