"""The plan catalogue: which plans there are and what each allows.

The limits, the trial's length and the prices are the product owner's to set, here and nowhere else.
No price has been chosen, so each one is None and the screen says "Price not set". Never put a guess.
Keep a plan's key for as long as a customer has it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

USD = 1_000_000
"""One US dollar, as ``Meter.AI_COST`` counts."""

PlanKey = Literal["unlimited", "trial", "team", "business"]


class Meter(StrEnum):
    """What a plan limits. The first two are counted as they are now, the rest by month."""

    SEATS = "seats"
    ALERTS = "alerts"
    ASSISTANT_MESSAGES = "assistant_messages"
    RESEARCH_RUNS = "research_runs"
    BACKTESTS = "backtests"
    AI_COST = "ai_cost"
    """What the AI model cost, in millionths of a US dollar. Every call to it counts."""

    @property
    def monthly(self) -> bool:
        return self not in (Meter.SEATS, Meter.ALERTS)


@dataclass(frozen=True, slots=True)
class Plan:
    key: PlanKey
    name: str
    about: str
    limits: Mapping[Meter, int | None]  # None: no limit
    price: str | None = None  # in words, such as "₹… a month". None: not set
    trial_days: int | None = None


def _limits(
    seats: int,
    alerts: int,
    assistant_messages: int,
    research_runs: int,
    backtests: int,
    ai_usd: int,
) -> dict[Meter, int | None]:
    return {
        Meter.SEATS: seats,
        Meter.ALERTS: alerts,
        Meter.ASSISTANT_MESSAGES: assistant_messages,
        Meter.RESEARCH_RUNS: research_runs,
        Meter.BACKTESTS: backtests,
        Meter.AI_COST: ai_usd * USD,
    }


UNLIMITED = Plan(
    "unlimited",
    "Self-hosted",
    "One company on its own server, without limits.",
    dict.fromkeys(Meter),
)
TRIAL = Plan(
    "trial",
    "Trial",
    "To try everything with a small group.",
    _limits(seats=3, alerts=10, assistant_messages=100, research_runs=10, backtests=20, ai_usd=5),
    trial_days=14,
)
OFFERED: tuple[Plan, ...] = (
    TRIAL,
    Plan(
        "team",
        "Team",
        "For one desk that works with it every day.",
        _limits(
            seats=10,
            alerts=100,
            assistant_messages=2_000,
            research_runs=100,
            backtests=300,
            ai_usd=50,
        ),
    ),
    Plan(
        "business",
        "Business",
        "For several desks.",
        _limits(
            seats=50,
            alerts=1_000,
            assistant_messages=15_000,
            research_runs=500,
            backtests=2_000,
            ai_usd=300,
        ),
    ),
)
PLANS: dict[str, Plan] = {plan.key: plan for plan in (UNLIMITED, *OFFERED)}
