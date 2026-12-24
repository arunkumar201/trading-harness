"""AI answers in the chat. Without it the chat still takes commands."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness.tools import Health

from harness_api.ai.caps import DATA_TERMS, SpendingSettings, gemini_key
from harness_api.integrations.spec import IntegrationSpec

if TYPE_CHECKING:
    from harness_api.services import Services


class ChatSettings(SpendingSettings):
    pass


async def _check(services: Services, chosen: ChatSettings) -> tuple[Health, str]:
    """One tiny question to the model. It costs a fraction of a cent, and the ledger counts it."""
    from harness_api.ai.probe import ask_model

    return await ask_model(services, "chat")


SPEC = IntegrationSpec(
    id="ai_chat",
    title="AI chat",
    summary="A Gemini model answers questions in the chat with this app's own tools and figures.",
    category="research",
    licence=f"LangGraph runs it (MIT). {DATA_TERMS}",
    adds=(
        "Free questions in the chat. Commands such as /quote work without it",
        "Draft paper orders from a sentence. A person still confirms each one",
        "Its cost in Admin, with a limit for each person and for the month",
    ),
    settings=ChatSettings,
    env=(gemini_key(),),
    setup="Put the key in .env as GEMINI_API_KEY and restart this app.",
    on_by_default=lambda env: env.gemini_api_key is not None,
    check=_check,
)
