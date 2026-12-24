"""Tests one lead rule on past prices, in a process of its own that a time limit can stop.

On all of NSE it takes a minute or so. One test runs at a time in each worker, whatever number of
backtests it may run at once, so that the other places stay free for people's own backtests.
"""

from __future__ import annotations

import sys
from datetime import timedelta
from functools import partial

from harness.tools import ToolError
from harness_analysis.leads import shares
from harness_analysis.leads.evaluate import Report, evaluate
from harness_analysis.leads.rules import pick
from harness_market import AnnouncementStore

from harness_api.backtests import ProviderFactory, Worker, loaded
from harness_api.lead_tests import ANNOUNCEMENT, shown
from harness_api.worker.jobs.backtest import _limit_memory
from harness_api.worker.runner import Failed, NotYet, Run, in_thread

_LOOK_AGAIN = timedelta(seconds=3)


class LeadTestJob:
    def __init__(self, factory: ProviderFactory, *, seconds: float, memory_mb: int) -> None:
        self._factory = factory
        self._seconds = seconds
        self._memory_mb = memory_mb
        self._busy = False

    async def __call__(self, run: Run) -> None:
        if "report" in run.progress:  # the worker before this one died just after saving
            return
        if self._busy:
            raise NotYet("Another rule is being tested.", _LOOK_AGAIN)
        self._busy = True
        worker = Worker(self._factory)
        try:
            report = await worker.run(self._seconds, _test, run.payload["rule"], self._memory_mb)
        except TimeoutError:
            raise Failed(f"The test took longer than {self._seconds:g} seconds.") from None
        except MemoryError:
            raise Failed(f"The test needed more than {self._memory_mb} MB of memory.") from None
        except ToolError as error:
            raise Failed(str(error)) from error
        finally:
            try:
                await in_thread(partial(worker.stop, wait=True))
            finally:
                self._busy = False
        await run.save({"report": shown(report).model_dump(mode="json")})


def _test(rule: str, memory_mb: int) -> Report:
    """Runs in the other process."""
    _limit_memory(memory_mb)
    provider = loaded()
    panel, meta = provider.panel(shares(provider, gone=True)), provider.meta()
    alone = partial(pick, only=(rule,))
    if rule != ANNOUNCEMENT:
        return evaluate(alone, panel, meta)
    news = AnnouncementStore().newest(limit=sys.maxsize - 1)
    if not news.items or news.synthetic != provider.synthetic:  # never made up beside real prices
        raise ToolError("No company announcements are loaded for these stocks.")
    meta.issues += news.issues
    # Days before the first announcement would count as quiet days of the rule.
    start = min(news.items[-1].date, provider.last_session())
    return evaluate(alone, panel, meta, news.items, start=start)
