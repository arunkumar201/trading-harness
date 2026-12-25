"""BSE's end-of-day price files."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness_api.daily_prices import source
from harness_api.integrations.spec import IntegrationSpec

if TYPE_CHECKING:
    from harness_api.settings import Settings


def _defaults(env: Settings) -> source.PriceSettings:
    return source.PriceSettings(terms_checked="bse" in env.daily_prices)


SPEC = IntegrationSpec(
    id="bse_prices",
    title="BSE daily prices",
    summary="BSE's own file of every stock's day, collected each evening and kept for later use. "
    "The screens show NSE prices.",
    category="data",
    licence="The files are BSE's, and its terms decide whether a paid product may show them: "
    "assume that you need a licence or a licensed vendor.",
    adds=(
        "Each day's BSE prices from 18:00, with a check for missing days",
        "Loading of past days since January 2025, from the Data panel",
    ),
    settings=source.PriceSettings,
    processes=("api", "worker"),
    on_by_default=source.in_env("bse"),
    defaults=_defaults,
    connect=source.connect("bse"),
    check=source.check("bse"),
    jobs=source.jobs("bse"),
)
