from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from harness_prediction.registry import FileModelRegistry
from harness_prediction.store import SqliteForecastStore
from harness_prediction.tools import (
    EXPERIMENTAL_WARNING,
    SAMPLE_WARNING,
    ErrorCode,
    PredictionTools,
    ToolResult,
)
from harness_prediction.types import (
    DataKind,
    Forecast,
    ForecastSpec,
    ModelCard,
    ModelStatus,
    RankedStock,
    Ranking,
    RankingPolicy,
    ReleaseCheck,
)

DAY = date(2026, 1, 5)
CREATED = datetime(2026, 1, 5, 12, tzinfo=UTC)
SPECS = {
    5: ForecastSpec(horizon=5, target=0.03, loss=0.03),
    20: ForecastSpec(horizon=20, target=0.08, loss=0.06),
}


def forecast(
    instrument: str = "NSE:M&M",
    as_of: date = DAY,
    model: str = "good",
    horizon: int = 5,
    status: ModelStatus = ModelStatus.APPROVED,
    kind: DataKind = DataKind.REAL,
    is_backfill: bool = False,
    created_at: datetime = CREATED,
) -> Forecast:
    spec = SPECS[horizon]
    return Forecast(
        forecast_id=Forecast.make_id(model, instrument, as_of, spec),
        instrument_id=instrument,
        as_of_session=as_of,
        created_at=created_at,
        is_backfill=is_backfill,
        spec=spec,
        expected_return=0.02,
        prob_positive=0.6,
        prob_target=0.4,
        prob_loss=0.2,
        round_trip_cost=0.005,
        reference_close=2500.0,
        median_turnover=1e9,
        daily_volatility=0.015,
        regime="calm",
        model_id=model,
        model_status=status,
        data_kind=kind,
        data_fingerprint="abc",
    )


def card(model_id: str, status: ModelStatus, kind: DataKind = DataKind.REAL) -> ModelCard:
    return ModelCard(
        model_id=model_id,
        created_at=CREATED,
        spec=SPECS[5],
        status=status,
        data_kind=kind,
        data_source="test",
        data_fingerprint="d1",
        train_start=date(2020, 1, 1),
        train_end=date(2025, 12, 1),
        label_end=date(2025, 12, 8),
        instruments=200,
        rows=1000,
        feature_names=("ret_5",),
        feature_fingerprint="f1",
        settings={},
        library_versions={},
        code_version="c1",
        checks=(
            ReleaseCheck(name="beats", passed=status is ModelStatus.APPROVED, detail="details"),
        ),
        report={"rank_ic": 0.03},
    )


def fake_rank(forecasts: Sequence[Forecast], spec: ForecastSpec, policy: RankingPolicy) -> Ranking:
    """Rank in the given order; enough to see what the tool passes in and hands back."""
    allowed = [
        f for f in forecasts if policy.allow_experimental or f.model_status is ModelStatus.APPROVED
    ][: policy.max_names]
    return Ranking(
        as_of_session=forecasts[0].as_of_session,
        spec=spec,
        bullish=tuple(
            RankedStock(rank=n, score=1.0 / n, forecast=f) for n, f in enumerate(allowed, 1)
        ),
        bearish=(),
        considered=len(forecasts),
        rejected={},
        note="",
        data_kind=forecasts[0].data_kind,
        model_status=forecasts[0].model_status,
    )


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteForecastStore]:
    with SqliteForecastStore(tmp_path / "f.db") as opened:
        yield opened


@pytest.fixture
def registry(tmp_path: Path) -> FileModelRegistry:
    return FileModelRegistry(tmp_path / "models")


@pytest.fixture
def tools(
    store: SqliteForecastStore, registry: FileModelRegistry, monkeypatch: pytest.MonkeyPatch
) -> PredictionTools:
    monkeypatch.setattr("harness_prediction.tools.rank", fake_rank)
    return PredictionTools(store, registry)


def data(result: ToolResult) -> dict[str, Any]:
    assert result.ok, result.error
    assert result.error is None
    assert result.data is not None
    json.dumps(result.data, allow_nan=False)
    return result.data


def code(result: ToolResult) -> ErrorCode:
    assert not result.ok
    assert result.data is None
    assert result.error is not None
    return result.error.code


def test_specs_are_complete_and_json(tools: PredictionTools) -> None:
    specs = {spec.name: spec for spec in tools.specs()}
    assert set(specs) == {
        "get_stock_forecast",
        "get_stock_rankings",
        "get_forecast_history",
        "list_prediction_models",
        "get_prediction_model_report",
    }
    for spec in specs.values():
        assert spec.description
        schema = json.loads(json.dumps(spec.input_schema))
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert "$ref" not in json.dumps(schema)
    assert specs["get_stock_rankings"].input_schema["required"] == ["horizon"]
    kind = specs["get_stock_forecast"].input_schema["properties"]["data_kind"]
    assert (kind["default"], kind["enum"]) == ("real", ["real", "sample"])


def test_stock_forecast_gives_one_answer_per_horizon(
    tools: PredictionTools, store: SqliteForecastStore
) -> None:
    store.save(
        [
            forecast(),
            forecast(
                model="new",
                status=ModelStatus.EXPERIMENTAL,
                created_at=CREATED + timedelta(hours=1),
            ),
            forecast(horizon=20),
        ]
    )
    result = tools.call("get_stock_forecast", {"instrument_id": " nse:m&m "})
    found = data(result)["forecasts"]
    assert [(f["spec"]["horizon"], f["model_id"]) for f in found] == [(5, "good"), (20, "good")]
    assert found[0]["net_expected_return"] == pytest.approx(0.015)
    assert result.warning is None
    only = tools.call("get_stock_forecast", {"instrument_id": "NSE:M&M", "horizon": 20})
    assert len(data(only)["forecasts"]) == 1


def test_sample_data_is_asked_for_and_always_labelled(
    tools: PredictionTools, store: SqliteForecastStore, registry: FileModelRegistry
) -> None:
    sample = {"kind": DataKind.SAMPLE, "status": ModelStatus.EXPERIMENTAL}
    store.save([forecast(model="toy", **sample)])  # type: ignore[arg-type]
    registry.save(card("toy", ModelStatus.EXPERIMENTAL, DataKind.SAMPLE), {})

    stock = {"instrument_id": "NSE:M&M"}
    calls: list[tuple[str, dict[str, Any]]] = [
        ("get_stock_forecast", stock),
        ("get_stock_rankings", {"horizon": 5}),
        ("get_forecast_history", {**stock, "horizon": 5}),
        ("list_prediction_models", {}),
    ]
    for name, arguments in calls:
        real = tools.call(name, arguments)
        assert "toy" not in real.model_dump_json()
        assert real.warning is None
        labelled = tools.call(name, {**arguments, "data_kind": "sample"})
        assert "toy" in json.dumps(data(labelled))
        assert labelled.warning == f"{SAMPLE_WARNING} {EXPERIMENTAL_WARNING}"
    report = tools.call("get_prediction_model_report", {"model_id": "toy"})
    assert report.warning is not None
    assert report.warning.startswith("SAMPLE DATA: ")


def test_rankings_pass_the_policy_and_session(
    tools: PredictionTools, store: SqliteForecastStore
) -> None:
    store.save([forecast(f"NSE:S{n}") for n in range(5)])
    store.save(
        [forecast("NSE:S0", DAY + timedelta(days=1), "trial", status=ModelStatus.EXPERIMENTAL)]
    )
    old = data(
        tools.call("get_stock_rankings", {"horizon": 5, "as_of": "2026-01-05", "max_names": 2})
    )
    assert [s["forecast"]["instrument_id"] for s in old["bullish"]] == ["NSE:S0", "NSE:S1"]
    assert old["bullish"][0]["forecast"]["net_expected_return"] == pytest.approx(0.015)
    assert (old["model_id"], old["considered"], old["bearish"]) == ("good", 5, [])

    blocked = tools.call("get_stock_rankings", {"horizon": 5})
    assert data(blocked)["bullish"] == []
    assert blocked.warning == EXPERIMENTAL_WARNING
    allowed = tools.call("get_stock_rankings", {"horizon": 5, "allow_experimental": True})
    assert len(data(allowed)["bullish"]) == 1


def test_history_counts_live_forecasts(tools: PredictionTools, store: SqliteForecastStore) -> None:
    store.save([forecast(is_backfill=True), forecast(as_of=DAY + timedelta(days=1))])
    arguments = {"instrument_id": "NSE:M&M", "horizon": 5}
    found = data(tools.call("get_forecast_history", arguments))
    assert (found["count"], found["live_count"]) == (2, 1)
    recent = tools.call("get_forecast_history", {**arguments, "since": "2026-01-06"})
    assert data(recent)["count"] == 1
    assert data(tools.call("get_forecast_history", {**arguments, "horizon": 20}))["count"] == 0


def test_models_are_listed_and_reported(
    tools: PredictionTools, registry: FileModelRegistry
) -> None:
    registry.save(card("good", ModelStatus.APPROVED), {})
    registry.save(card("bad", ModelStatus.EXPERIMENTAL), {})
    listed = tools.call("list_prediction_models", {"horizon": 5})
    models = {model["model_id"]: model for model in data(listed)["models"]}
    assert models["good"]["failed_checks"] == []
    assert models["bad"]["failed_checks"] == ["beats"]
    assert listed.warning == EXPERIMENTAL_WARNING
    assert data(tools.call("list_prediction_models", {"horizon": 20}))["models"] == []
    report = tools.call("get_prediction_model_report", {"model_id": "good"})
    assert data(report)["model"]["report"] == {"rank_ic": 0.03}
    assert report.warning is None


@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("place_order", {}, ErrorCode.UNKNOWN_TOOL),
        ("get_stock_forecast", {}, ErrorCode.INVALID_ARGUMENTS),
        ("get_stock_forecast", None, ErrorCode.INVALID_ARGUMENTS),
        ("get_stock_forecast", {"instrument_id": "RELIANCE"}, ErrorCode.INVALID_ARGUMENTS),
        ("get_stock_forecast", {"instrument_id": "NSE:TCS"}, ErrorCode.NOT_FOUND),
        ("get_stock_rankings", {"horizon": 5}, ErrorCode.NOT_FOUND),
        ("get_stock_rankings", {"horizon": 0}, ErrorCode.INVALID_ARGUMENTS),
        ("get_stock_rankings", {"horizon": 5, "extra": 1}, ErrorCode.INVALID_ARGUMENTS),
        (
            "get_forecast_history",
            {"instrument_id": "NSE:TCS", "horizon": 5, "limit": 251},
            ErrorCode.INVALID_ARGUMENTS,
        ),
        ("get_prediction_model_report", {"model_id": "../x"}, ErrorCode.INVALID_ARGUMENTS),
        ("get_prediction_model_report", {"model_id": "none"}, ErrorCode.NOT_FOUND),
    ],
)
def test_bad_calls_return_errors(
    tools: PredictionTools, name: str, arguments: Any, expected: ErrorCode
) -> None:
    assert code(tools.call(name, arguments)) is expected


def test_invalid_arguments_name_every_problem(tools: PredictionTools) -> None:
    result = tools.call("get_forecast_history", {"instrument_id": "bad", "horizon": "x"})
    assert result.error is not None
    assert "instrument_id: " in result.error.message
    assert "horizon: " in result.error.message
    assert "pydantic" not in result.error.message


def test_unexpected_failure_is_logged_not_leaked(
    store: SqliteForecastStore,
    registry: FileModelRegistry,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: object) -> Ranking:
        raise RuntimeError("secret /srv/path")

    monkeypatch.setattr("harness_prediction.tools.rank", broken)
    store.save([forecast()])
    with caplog.at_level(logging.ERROR):
        result = PredictionTools(store, registry).call("get_stock_rankings", {"horizon": 5})
    assert code(result) is ErrorCode.INTERNAL
    assert "secret" not in result.model_dump_json()
    assert "secret" in caplog.text


def test_damaged_model_is_reported(
    tools: PredictionTools, registry: FileModelRegistry, tmp_path: Path
) -> None:
    registry.save(card("good", ModelStatus.APPROVED), {})
    (tmp_path / "models" / "good" / "card.json").write_text("{}")
    result = tools.call("get_prediction_model_report", {"model_id": "good"})
    assert code(result) is ErrorCode.MODEL_DAMAGED


def test_tool_calls_stay_fast_with_20k_forecasts(
    tools: PredictionTools, store: SqliteForecastStore
) -> None:
    names = [f"NSE:S{n}" for n in range(250)]
    store.save(
        forecast(name, DAY + timedelta(days=day), horizon=horizon)
        for day in range(40)
        for horizon in SPECS
        for name in names
    )
    calls: list[tuple[str, dict[str, Any]]] = [
        ("get_stock_forecast", {"instrument_id": "NSE:S7"}),
        ("get_stock_rankings", {"horizon": 5}),
        ("get_forecast_history", {"instrument_id": "NSE:S7", "horizon": 5, "limit": 250}),
    ]
    for name, arguments in calls:
        times = []
        for _ in range(60):
            start = time.perf_counter()
            assert tools.call(name, arguments).ok
            times.append((time.perf_counter() - start) * 1000)
        times.sort()
        print(f"{name}: p50 {times[30]:.2f} ms, p95 {times[57]:.2f} ms")
        assert times[57] < 50


def test_a_later_backfill_does_not_replace_the_live_ranking(
    store: SqliteForecastStore, registry: FileModelRegistry
) -> None:
    live = forecast("NSE:INFY")
    backfill = live.model_copy(
        update={
            "forecast_id": "fc_backfill",
            "model_id": "newer",
            "is_backfill": True,
            "created_at": live.created_at + timedelta(days=1),
        }
    )
    store.save([live, backfill])
    tools = PredictionTools(store, registry)
    ranked = tools.call("get_stock_rankings", {"horizon": 5})
    assert data(ranked)["model_id"] == live.model_id
    assert "BACKFILL" not in (ranked.warning or "")
    one = data(tools.call("get_stock_forecast", {"instrument_id": "NSE:INFY", "horizon": 5}))
    assert one["forecasts"][0]["forecast_id"] == live.forecast_id


def test_a_ranking_made_only_of_backfill_says_so(
    store: SqliteForecastStore, registry: FileModelRegistry
) -> None:
    store.save([forecast().model_copy(update={"is_backfill": True})])
    result = PredictionTools(store, registry).call("get_stock_rankings", {"horizon": 5})
    assert "BACKFILL" in (result.warning or "")


@pytest.mark.parametrize(("low", "shown"), [(0.001, True), (-0.001, False), (None, False)])
def test_the_bearish_list_needs_its_own_test_and_uses_the_tested_limits(
    store: SqliteForecastStore, registry: FileModelRegistry, low: float | None, shown: bool
) -> None:
    fall = forecast("NSE:INFY").model_copy(update={"expected_return": -0.05, "prob_positive": 0.3})
    tested = card(fall.model_id, ModelStatus.APPROVED).model_copy(
        update={
            "report": {"portfolio": {"bearish_lag_universe": {"low": low}}},
            "settings": {"policy": {"bearish_max_prob": 0.35}},
        }
    )
    registry.save(tested, {})
    store.save([fall])
    tools = PredictionTools(store, registry)
    got = data(tools.call("get_stock_rankings", {"horizon": 5}))
    assert bool(got["bearish"]) is shown
    assert ("has not passed its own test" in got["note"]) is not shown
    # A stock the tested limits reject stays rejected when serving.
    stricter = tested.model_copy(
        update={"model_id": "strict", "settings": {"policy": {"bearish_max_prob": 0.2}}}
    )
    registry.save(stricter, {})
    newer = {"forecast_id": "fc_s", "model_id": "strict"}
    newer["created_at"] = fall.created_at + timedelta(days=1)
    store.save([fall.model_copy(update=newer)])
    assert data(tools.call("get_stock_rankings", {"horizon": 5}))["bearish"] == []
