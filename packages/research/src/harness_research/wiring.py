"""The one place an app joins research to its own database, tools and language model."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_research.checkpoint import RunTool
from harness_research.connector import AnalystConnector, StartConnector
from harness_research.model import LangChainModel
from harness_research.news import NoNews, SampleNews, SwitchedNews, ToolNews
from harness_research.service import Counted, ResearchService, Traced, uncounted
from harness_research.store import SqlRunStore
from harness_research.store_interface import Isolation
from harness_research.types import Depth, Limits, RunRecord, RunRules

log = logging.getLogger("harness_research")


@dataclass(frozen=True, slots=True)
class Research:
    service: ResearchService
    connector: AnalystConnector
    start: StartConnector
    store: SqlRunStore


def build_research(
    engine: AsyncEngine,
    run_tool: RunTool,
    *,
    chat_model: BaseChatModel | None,
    model_name: str,
    live_news: Callable[[], bool],
    sample_news: bool = True,
    limits: Limits | None = None,
    trace_id: Callable[[], str] = str,
    traced: Traced = nullcontext,
    requester: Callable[[], str] = str,
    rules: Callable[[Depth], RunRules] | None = None,
    closed: Callable[[Depth], str | None] = lambda depth: None,
    before: Callable[[Depth], Awaitable[None]] | None = None,
    paid_by: Callable[[RunRecord], AbstractContextManager[None]] | None = None,
    isolation: Isolation | None = None,
    use: Counted = uncounted,
) -> Research:
    """``run_tool`` is the app's tool runner. ``live_news`` says whether WorldMonitor is on now:
    without it the researchers read made-up sample news, and reports say so. ``sample_news`` is
    False beside real prices: then there is no news at all without it.

    ``chat_model`` is None when no key is set; reports then list facts without analysis. So do
    they for a model with no setting that caps a reply.

    ``trace_id`` gives the id of the request that queues a run, and the run is done inside
    ``traced`` with that id. ``requester`` names who is asking now: they reach only their own runs.
    ``rules``, ``closed``, ``before`` and ``paid_by`` are as in :class:`ResearchService`.
    ``isolation`` keeps the customers of the app apart.
    ``use`` counts each new run, or refuses it.

    Starting research is a tool of its own, ``StartConnector``, that the app registers.
    """
    limits = limits or Limits()
    model = None
    if chat_model is not None:
        # Without a cap on each reply, one call could pass the run's token and cost limits.
        fields = type(chat_model).model_fields
        cap = next((f for f in ("max_output_tokens", "max_tokens") if f in fields), None)
        if cap is None:  # research goes without the model; the rest of the app keeps it
            log.warning("research_model_without_reply_cap: %s", type(chat_model).__name__)
        else:
            capped = chat_model.model_copy(update={cap: limits.max_output_tokens})
            model = LangChainModel(capped, model_name)
    news = SwitchedNews(live_news, ToolNews(run_tool), SampleNews() if sample_news else NoNews())
    store = SqlRunStore(engine, isolation=isolation)
    service = ResearchService(
        store,
        run_tool,
        news,
        model,
        limits=limits,
        trace_id=trace_id,
        traced=traced,
        requester=requester,
        rules=rules,
        closed=closed,
        before=before,
        paid_by=paid_by,
        isolation=isolation,
        use=use,
    )
    return Research(
        service, AnalystConnector(service, run_tool, starts=False), StartConnector(service), store
    )
