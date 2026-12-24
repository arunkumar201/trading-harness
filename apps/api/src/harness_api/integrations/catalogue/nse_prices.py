"""NSE's end-of-day price files, and the splits and bonuses that go with them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import Field

from harness_api.daily_prices import source
from harness_api.integrations.spec import IntegrationJob, IntegrationSpec

if TYPE_CHECKING:
    from harness_api.services import Services
    from harness_api.settings import Settings

ID = "nse_prices"


class NsePriceSettings(source.PriceSettings):
    share_actions: bool = Field(
        default=True, title="Collect splits and bonuses from NSE's website each evening"
    )


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.worker.jobs import share_actions

    def wanted() -> bool:
        return services.integrations.settings(ID, NsePriceSettings).share_actions

    run = share_actions.collect(services.settings.market_data_dir, wanted)
    return {
        **source.jobs("nse")(services),
        share_actions.KIND: IntegrationJob(run, share_actions.plan),
    }


def _in_env(env: Settings) -> bool:
    """Named itself, or as the prices that the screens show."""
    shown = env.market_provider == "bhavcopy" and env.market_sync
    return shown or "nse" in env.daily_prices


def _defaults(env: Settings) -> NsePriceSettings:
    # Whoever chose it in .env was told there to check the terms.
    return NsePriceSettings(terms_checked=_in_env(env))


SPEC = IntegrationSpec(
    id=ID,
    title="NSE daily prices",
    summary="The exchange's own file of every stock's day, collected each evening.",
    category="data",
    licence="The files are NSE's, and its terms decide whether a paid product may show them: "
    "assume that you need a licence or a licensed vendor. The code that applies splits comes "
    "from OpenQuant (Apache-2.0).",
    adds=(
        "Each day's NSE prices from 18:00, with a check for missing days",
        "Loading of past days, from the Data panel",
        "Splits and bonuses, so that they don't show as price jumps",
    ),
    settings=NsePriceSettings,
    setup="The screens show these prices with MARKET_PROVIDER=bhavcopy in .env and a restart.",
    processes=("api", "worker"),
    on_by_default=_in_env,
    defaults=_defaults,
    connect=source.connect("nse"),
    check=source.check("nse"),
    jobs=_jobs,
)
