"""Sample forecasts as the app makes them: trained in a worker, on record, then scored."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from api_support import LAST_SESSION, PROVIDER, Client, DemoProvider, until
from harness.market import MarketDataProvider
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import Health
from harness_api.forecasts import Forecasts
from harness_prediction import ForecastSpec, TrainSettings
from harness_prediction.models import LightGbmSettings

FOLDER = Path("data/forecasts")  # where the app of the ``client`` fixture looks
SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
# One quick test period. What the model is worth doesn't matter here.
QUICK = TrainSettings(
    min_train_sessions=600,
    test_sessions=120,
    calibration_blocks=2,
    bootstrap_rounds=100,
    lightgbm=LightGbmSettings(trees=5),
)
ID = "NSE:ZELQORA"


async def make(client: Client, now: Callable[[], datetime] | None = None) -> None:
    """What the API does after a close, on the newest session of ``PROVIDER``."""
    alerts = client.services.alerts
    assert alerts is not None
    session = PROVIDER.last_session()
    maker = Forecasts(FOLDER, PROVIDER, specs=[SPEC], settings=QUICK)
    try:
        prices = partial(DemoProvider, end=session)
        await maker.make(session, prices, alerts.service, now or SessionClock(PROVIDER))
    finally:
        maker.close()


async def call(client: Client, tool: str, /, **arguments: Any) -> dict[str, Any]:
    reply = await client.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})
    assert reply.status_code == 200, reply.text
    result: dict[str, Any] = reply.json()
    return result


async def scores(client: Client) -> dict[str, Any]:
    result = await call(
        client, "get_forecast_scorecard", horizon_sessions=5, is_sample=True, decision=None
    )
    found: dict[str, Any] = result["data"]["scorecard"]["overall"]
    return found


async def test_a_forecast_is_shown_put_on_record_and_scored_later(client: Client) -> None:
    ask = {"arguments": {"horizon": 5}}
    reply = await client.post("/api/v1/tools/get_stock_rankings", json=ask)
    assert reply.status_code == 400
    assert reply.json()["error"]["message"] == "No sample forecasts are saved for horizon 5."

    await make(client)

    ranking = await call(client, "get_stock_rankings", horizon=5)
    assert ranking["synthetic"] and ranking["summary"].startswith("SAMPLE DATA: ")
    data = ranking["data"]
    assert (data["model_status"], data["data_kind"]) == ("experimental", "sample")
    assert data["rejected"] == {"model_not_approved": data["considered"]}
    assert data["as_of_session"] == LAST_SESSION.isoformat()
    (shown,) = (await call(client, "get_stock_forecast", instrument_id=ID))["data"]["forecasts"]
    assert not shown["is_backfill"]
    (model,) = (await call(client, "list_prediction_models"))["data"]["models"]
    assert model["model_id"] == data["model_id"]
    assert "real_data" in model["failed_checks"]

    before = await scores(client)
    assert (before["total"], before["pending"], before["late"]) == (data["considered"],) * 2 + (0,)
    assert before["hit_rate"] is None, "nothing is known yet"
    (kept,) = (await call(client, "list_forecasts", instrument_id=ID))["data"]["forecasts"]
    assert kept["forecast_id"] == shown["forecast_id"]
    assert kept["rejection_reasons"] == ["model_not_approved"] and kept["is_sample"]
    assert kept["recorded_at"][:10] == LAST_SESSION.isoformat() < kept["target_day"]

    PROVIDER.next_session()
    await make(client)
    assert (await call(client, "list_prediction_models"))["data"]["count"] == 1, "no new training"
    assert (await scores(client))["total"] == 2 * before["total"]

    for _ in range(4):
        PROVIDER.next_session()
    alerts = client.services.alerts
    assert alerts is not None
    await asyncio.to_thread(alerts.service.score_forecasts)  # the API does this every 10 minutes
    after = await scores(client)
    assert (after["n"], after["pending"]) == (before["total"], before["total"])
    assert 0 <= after["hit_rate"] <= 1
    scored = await call(client, "get_forecast", forecast_id=kept["forecast_id"])
    outcome = scored["data"]["outcome"]
    assert outcome["status"] == "scored" and outcome["measurement"]["entry_basis"] == "next_open"

    await make(client)  # a restart that finds the work done changes nothing
    assert (await scores(client))["total"] == 3 * before["total"]
    await make(client)
    assert (await scores(client))["total"] == 3 * before["total"]


async def test_a_forecast_made_after_the_next_open_never_counts(client: Client) -> None:
    monday_noon = datetime(2026, 12, 21, 6, 30, tzinfo=UTC)
    await make(client, lambda: monday_noon)
    (shown,) = (await call(client, "get_stock_forecast", instrument_id=ID))["data"]["forecasts"]
    assert shown["is_backfill"]
    assert (await scores(client))["total"] == 0


def _broken() -> MarketDataProvider:
    raise ValueError("no prices")


async def test_a_failure_is_said_and_the_app_goes_on(client: Client, tmp_path: Path) -> None:
    alerts = client.services.alerts
    assert alerts is not None
    maker = Forecasts(tmp_path / "other", PROVIDER, specs=[SPEC], settings=QUICK)
    work = asyncio.create_task(maker.keep_making(_broken, alerts.service, SessionClock(PROVIDER)))
    try:

        async def told() -> bool:
            health, detail = await maker.connector.status()
            return health is Health.DEGRADED and "failed" in detail

        await until(told, 30)
        assert not work.done()
    finally:
        work.cancel()
        await asyncio.gather(work, return_exceptions=True)
        maker.close()


async def test_real_prices_get_no_forecast(tmp_path: Path) -> None:
    maker = Forecasts(tmp_path / "real", FrameProvider(frame({"INFY": [1.0, 2.0]})))
    try:
        health, detail = await maker.connector.status()
    finally:
        maker.close()
    assert health is Health.NOT_CONFIGURED
    assert "sample prices only" in detail
