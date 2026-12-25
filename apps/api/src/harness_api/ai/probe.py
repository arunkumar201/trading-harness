"""The "Test connection" button of the AI: one tiny question."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness.tools import Health
from harness_research.budget import LimitReached
from langchain_core.messages import HumanMessage

from harness_api.ai.caps import Feature
from harness_api.ai.ledger import CapReached, paid_by
from harness_api.billing.ai import AiBudgetUsed
from harness_api.context import caller

if TYPE_CHECKING:
    from harness_api.services import Services

_WORDS = "Reply with the word ok."


async def ask_model(services: Services, feature: Feature) -> tuple[Health, str]:
    model = services.model
    if model is None:
        return Health.NOT_CONFIGURED, "There is no key in .env, or the app was not restarted since."
    try:
        with paid_by(feature, caller().owner):
            await model.ainvoke([HumanMessage(_WORDS)])
    except (CapReached, AiBudgetUsed) as refused:
        return Health.DEGRADED, f"The model was not asked. {refused.args[0]}"
    except LimitReached as limit:
        return Health.DEGRADED, f"The model was not asked. It stopped at {limit}."
    except Exception as error:  # whatever the provider raises. Its text may hold the key
        return Health.DOWN, f"The model did not answer ({type(error).__name__})."
    return (
        Health.OK,
        f"{services.settings.gemini_model} answered. This test cost a fraction of a cent.",
    )
