"""Runs only where packages/harness is installed, because the connector plugs into it."""

import asyncio

import pytest

pytest.importorskip("harness.tools")

from harness.tools import Effect, Health, ToolError, ToolInput, ToolRegistry
from harness.tools.testing import assert_tool_contract

from harness_prediction.connector import PredictionConnector
from harness_prediction.engine import forecast, train
from harness_prediction.evaluate import TrainSettings
from harness_prediction.models import LightGbmSettings
from harness_prediction.registry import FileModelRegistry
from harness_prediction.sample import sample_market
from harness_prediction.store import SqliteForecastStore
from harness_prediction.types import DataKind, ForecastSpec


def test_every_tool_works_through_the_app_registry(tmp_path):
    store, models = SqliteForecastStore(tmp_path / "f.sqlite"), FileModelRegistry(tmp_path / "m")
    connector = PredictionConnector(store, models, data_kind=DataKind.SAMPLE)
    app = ToolRegistry([connector])
    assert all(t.effect is Effect.READ for t in app.tools())
    assert all(issubclass(t.input_model, ToolInput) for t in app.tools())
    assert asyncio.run(connector.status())[0] is Health.NOT_CONFIGURED
    with pytest.raises(ToolError, match="No sample forecasts"):
        asyncio.run(app.run("get_stock_rankings", {"horizon": 5}))

    data = sample_market(stocks=12, sessions=260)
    settings = TrainSettings(
        min_train_sessions=120, lightgbm=LightGbmSettings(trees=5), bootstrap_rounds=100
    )
    card = train(data, ForecastSpec(horizon=5, target=0.03, loss=0.03), settings, models)
    store.save(forecast(data, card.model_id, models))
    assert asyncio.run(connector.status())[0] is Health.DEGRADED
    calls = {
        "get_stock_forecast": {"instrument_id": "NSE:SAMPLE001"},
        "get_stock_rankings": {"horizon": 5},
        "get_forecast_history": {"instrument_id": "NSE:SAMPLE001", "horizon": 5},
        "list_prediction_models": {},
        "get_prediction_model_report": {"model_id": card.model_id},
    }
    assert set(calls) == {t.name for t in app.tools()}
    for name, arguments in calls.items():
        result = asyncio.run(assert_tool_contract(app.get(name), arguments))
        assert result.synthetic
        assert result.summary.startswith("SAMPLE DATA")
    store.close()
