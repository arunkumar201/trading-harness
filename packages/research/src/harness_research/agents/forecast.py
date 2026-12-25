"""The forecast researcher: what the app's saved forecasts say, and how far they can be trusted.

A report gives no odds, so the chance of a gain is told only as the way the model leans.
"""

from __future__ import annotations

from typing import Any

from harness_research.agents.base import UNPROVEN, Desk, Specialist, source
from harness_research.checkpoint import Findings


def _proven(said: dict[str, Any]) -> bool:
    """Whether the model is in use and has enough finished forecasts to be judged by."""
    return bool(said["model_stage"] == "active" and said["track_record_long_enough"])


def _lines(symbol: str, said: dict[str, Any]) -> list[str]:
    # Rounded before the costs come off, so the three figures add up as shown.
    move = round(said["expected_return"] * 100, 2)
    cost = round(said["round_trip_cost"] * 100, 2)
    model = f"Model {said['model']}"
    doubt = "" if _proven(said) else ", which is not proven,"
    lean = "a gain" if said["probability"] >= 0.5 else "no gain"
    ahead = "session" if said["horizon"] == 1 else f"{said['horizon']} sessions"
    late = " It was made late, so it is not a live forecast." if said["late"] else ""
    return [
        f"{model}{doubt} expects {symbol} to move {move:+.2f}% over the {ahead} "
        f"after {said['as_of']}, or {move - cost:+.2f}% after costs of {cost:.2f}%. It leans "
        f"towards {lean} before costs.{late}",
        f"{model}: {said['track_record']}",
    ]


async def gather(desk: Desk) -> Findings:
    symbol = desk.symbol
    result = await desk.tool("get_stock_forecast", {"symbol": symbol})
    out = Findings()
    for said in result.data["forecasts"]:
        horizon = said["horizon"]
        name = "forecast-" if _proven(said) and not said["late"] else UNPROVEN
        out.sources.append(
            source(result, f"{name}{horizon}", f"A forecast of {symbol}", _lines(symbol, said))
        )
        if not _proven(said):
            out.warnings.append(
                f"The forecast model {said['model']} is not proven, so give it no weight."
            )
    out.unknown += [
        f"A forecast for {refused['horizon']} sessions. Model {refused['model_id']} gave none, "
        f"because of this: {refused['reason']}."
        for refused in result.data["without"]
    ]
    # With real prices the tool gives no figure of a model that is not approved.
    out.unknown += [
        f"A forecast for {held['horizon']} sessions. There is one, but its model is not proven, so "
        "its figures are left out."
        for held in result.data["held_back"]
    ]
    if not out.sources and (why := result.data["why_none"]):
        out.unknown.append(f"What a forecast model says. {why}")
    return out


FORECAST = Specialist("forecast", "forecast.v1", frozenset({"get_stock_forecast"}), gather)
