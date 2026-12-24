"""How to switch on or repair each service, in the names of the settings.

Only an admin gets these, in ``/api/v1/services``. Everyone else reads ``detail``, which has no
setting, command or file name in it.
"""

from __future__ import annotations

_HINTS = {
    "market": (
        "MARKET_PROVIDER=bhavcopy in .env and a restart show the NSE prices that the worker "
        "collects. Turn on NSE daily prices in Admin > Integrations and load past days in the "
        "Data panel first."
    ),
    "worldmonitor": (
        "WORLDMONITOR_URL and WORLDMONITOR_API_KEY in .env connect it. "
        "scripts/worldmonitor.sh fills in both. Admin > Integrations turns it on and off."
    ),
    "announcements": "`oq sync-announcements` loads real ones. Check NSE's terms of use first.",
    "analyst": "GEMINI_API_KEY in .env connects an AI model.",
    "ai_research": (
        "GEMINI_API_KEY in .env connects an AI model. "
        "Admin > Integrations turns research on and off."
    ),
    "monitoring": (
        "HARNESS_NOTIFY_* in .env sends alerts by Telegram, e-mail or webhook too. "
        "They always show in the app."
    ),
    "forecasts": "`python -m harness_api.worker.models` lists the models and puts one in use.",
}


def setup_hint(service: str) -> str | None:
    return _HINTS.get(service)
