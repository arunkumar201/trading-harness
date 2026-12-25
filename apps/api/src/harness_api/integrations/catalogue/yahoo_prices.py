"""Yahoo Finance for a listed share with no stored price: the owner's backup, off until chosen."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from harness.tools import Health, Tool, ToolError
from pydantic import Field

from harness_api.integrations.spec import IntegrationSettings, IntegrationSpec

if TYPE_CHECKING:
    from harness_api.services import Services

ID = "yahoo_prices"
TITLE = "Yahoo Finance prices (unofficial backup)"


class YahooSettings(IntegrationSettings):
    terms_checked: bool = Field(
        default=False,
        title="Our use of Yahoo Finance fits its terms",
        description="Somebody read the terms. Nothing is asked for before.",
    )


def _need_terms(chosen: YahooSettings) -> None:
    if not chosen.terms_checked:
        raise ToolError("Read Yahoo's terms first, and say so in the settings here.")


class Yahoo:
    """It has no tools of its own: only the chart reads it, through the bars route."""

    name, title = ID, TITLE

    def tools(self) -> Iterable[Tool]:
        return ()

    async def status(self) -> tuple[Health, str]:
        return Health.OK, "Asked only when the owner opens a stock with no stored price."


async def _connect(services: Services, chosen: YahooSettings) -> Yahoo:
    _need_terms(chosen)
    return Yahoo()


async def _check(services: Services, chosen: YahooSettings) -> tuple[Health, str]:
    """Looks for the loader only. Yahoo is not asked."""
    from harness_market.providers.vibe import VibeSource

    _need_terms(chosen)
    try:
        VibeSource.yahoo()
    except RuntimeError as error:
        return Health.DOWN, str(error)
    return Health.OK, "The loader is installed. This check does not ask Yahoo."


SPEC = IntegrationSpec(
    id=ID,
    title=TITLE,
    summary="A chart for a listed share that has no stored price.",
    category="data",
    licence="Yahoo's terms ban collecting by machine without its permission, and its help pages "
    "ban redistribution. The feed is unofficial. For the owner's private use only.",
    adds=(
        "A daily chart, labelled as Yahoo's, when the owner opens a stock with no stored price",
        "Nothing else: rankings, backtests, forecasts and paper orders never see these prices",
    ),
    settings=YahooSettings,
    setup="Nothing to install: the loader comes with the app.",
    processes=("api",),
    connect=_connect,
    check=_check,
)
