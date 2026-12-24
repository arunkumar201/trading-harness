"""The one place an app joins research to its own database, tools and language model."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_research.checkpoint import RunTool
from harness_research.connector import AnalystConnector
from harness_research.model import LangChainModel
from harness_research.news import NewsSource, SampleNews, ToolNews
from harness_research.service import Counted, ResearchService, Traced, uncounted
from harness_research.store import SqlRunStore
from harness_research.store_interface import Isolation
from harness_research.types import Limits

log = logging.getLogger("harness_research")


@dataclass(frozen=True, slots=True)
class Research:
    service: ResearchService
    connector: AnalystConnector
    store: SqlRunStore


def build_research(
    engine: AsyncEngine,
    run_tool: RunTool,
    *,
    chat_model: BaseChatModel | None,
    model_name: str,
    live_news: bool,
    limits: Limits | None = None,
    trace_id: Callable[[], str] = str,
    traced: Traced = nullcontext,
    requester: Callable[[], str] = str,
    isolation: Isolation | None = None,
    use: Counted = uncounted,
) -> Research:
    """``run_tool`` is the app's tool runner. ``live_news`` is whether WorldMonitor is set up:
    without it the researchers read made-up sample news, and reports say so.

    ``chat_model`` is None when no key is set; reports then list facts without analysis. So do
    they for a model with no setting that caps a reply.

    ``trace_id`` gives the id of the request that queues a run, and the run is done inside
    ``traced`` with that id. ``requester`` names who is asking now: they reach only their own runs.
    ``isolation`` keeps the customers of the app apart.
    ``use`` counts each new run, or refuses it.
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
    news: NewsSource = ToolNews(run_tool) if live_news else SampleNews()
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
        isolation=isolation,
        use=use,
    )
    return Research(service, AnalystConnector(service, run_tool), store)
