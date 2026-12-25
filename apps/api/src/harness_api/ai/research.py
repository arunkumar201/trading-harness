"""Who may start research now, and what a run may use: the admin's settings, asked each time."""

from __future__ import annotations

from collections.abc import Callable

from harness_research.types import Depth, Limits, RunRules

from harness_api.ai.caps import Feature
from harness_api.ai.ledger import Ledger
from harness_api.ai.settings import CommitteeSettings, ResearchSettings
from harness_api.billing import Billing
from harness_api.integrations.switches import Switches

RESEARCH, COMMITTEE = "ai_research", "research_committee"


def feature_of(depth: Depth) -> Feature:
    return "committee" if depth == "committee" else "research"


class ResearchPolicy:
    def __init__(
        self,
        switches: Switches,
        ledger: Ledger,
        billing: Billing,
        requester: Callable[[], str],
    ) -> None:
        self._switches = switches
        self._ledger = ledger
        self._billing = billing
        self._requester = requester

    def closed(self, depth: Depth) -> str | None:
        if not self._switches.is_on(RESEARCH):
            return "AI research is switched off. Whoever runs this server can turn it on."
        if depth == "committee" and self._switches.state(COMMITTEE) == "needs_setup":
            return (
                "The research committee needs an AI model, and none is connected. Whoever runs "
                "this server can connect one."
            )
        if depth == "committee" and not self._switches.is_on(COMMITTEE):
            return (
                "The research committee is switched off. Whoever runs this server can turn it on."
            )
        return None

    def rules(self, depth: Depth) -> RunRules:
        base = self._switches.settings(RESEARCH, ResearchSettings)
        prices = self._ledger.prices
        limits = Limits(
            max_cost_usd=base.max_cost_usd,
            input_usd_per_million=float(prices.input_usd),
            output_usd_per_million=float(prices.output_usd),
        )
        if depth == "standard":
            return RunRules(
                limits=limits,
                max_active=base.runs_at_once,
                max_per_day=base.runs_per_day,
                max_active_all=base.runs_at_once_all,
            )
        more = self._switches.settings(COMMITTEE, CommitteeSettings)
        return RunRules(
            limits=limits.model_copy(
                update={
                    "max_tokens": 150_000,
                    "max_cost_usd": more.max_cost_usd,
                    "max_steps": 40,
                    "max_seconds": 420.0,
                }
            ),
            rounds=more.rounds,
            max_active=base.runs_at_once,
            max_per_day=more.runs_per_day,
            max_active_all=base.runs_at_once_all,
        )

    async def before(self, depth: Depth) -> None:
        await self._ledger.check(feature_of(depth), self._requester())
        await self._billing.check_ai()
