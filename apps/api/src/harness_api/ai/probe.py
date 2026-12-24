"""The "Test connection" button of the AI: one tiny question."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness.tools import Health
from langchain_core.messages import HumanMessage

from harness_api.context import caller

if TYPE_CHECKING:
    from harness_api.services import Services

_WORDS = "Reply with the word ok."


async def ask_model(services: Services) -> tuple[Health, str]:
    model = services.model
    if model is None:
        return Health.NOT_CONFIGURED, "There is no key in .env, or the app was not restarted since."
    ticket = await services.ledger.reserve("chat", caller().owner, 20, 200)
    try:
        reply = await model.ainvoke([HumanMessage(_WORDS)])
    except Exception as error:  # whatever the provider raises. Its text may hold the key
        await services.ledger.settle(ticket, None, None, failed=True)
        return Health.DOWN, f"The model did not answer ({type(error).__name__})."
    used = getattr(reply, "usage_metadata", None) or {}
    await services.ledger.settle(ticket, used.get("input_tokens"), used.get("output_tokens"))
    return (
        Health.OK,
        f"{services.settings.gemini_model} answered. This test cost a fraction of a cent.",
    )
