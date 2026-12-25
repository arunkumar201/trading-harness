"""Forecasts over the API and in the chat, each with its track record.

The rows are written as old ones: the record itself refuses a forecast whose result is known, so
these tests put them in with the clock's trigger out of the way.
"""

from __future__ import annotations

import asyncio
import builtins
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from api_support import (
    LAST_SESSION,
    PROVIDER,
    Client,
    Connect,
    DemoProvider,
    ScriptedModel,
    Step,
)
from harness.calendar import IST, sample_calendar
from harness.market import DataMeta
from harness.tools.testing import assert_tool_contract
from harness_api.chat.chances import missing_words
from harness_api.db import ForecastRow, ModelRow
from harness_api.track_record import NEEDED, Saved, results, summarise
from harness_prediction import DataKind, Forecast, ForecastSpec, ModelStatus, NoForecast
from harness_prediction.types import FeatureWeight
from sqlalchemy import insert, text, update

CALENDAR = sample_calendar()  # these tests use sample prices
SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
CLOSES = PROVIDER.panel([i.symbol for i in PROVIDER.instruments()])
SYMBOLS = [i.symbol for i in PROVIDER.instruments()]
STOCK = SYMBOLS[0]
FORBIDDEN = re.compile(r"expected profit|guaranteed", re.IGNORECASE)


def move(day: date, sessions: int) -> date:
    for _ in range(abs(sessions)):
        day = CALENDAR.next_session(day) if sessions > 0 else CALENDAR.previous_session(day)
    return day


def actual(symbol: str, day: date) -> float:
    """Bought at the next open, sold at the close five sessions after ``day``."""
    opened = CLOSES["open"][symbol].loc[str(move(day, 1))]
    return float(CLOSES["close"][symbol].loc[str(move(day, 5))] / opened - 1)


def say(symbol: str, day: date, chance: float, model: str = "m1", **changed: Any) -> Forecast:
    return Forecast(
        **{
            "forecast_id": Forecast.make_id(model, f"NSE:{symbol}", day, SPEC),
            "instrument_id": f"NSE:{symbol}",
            "as_of_session": day,
            "created_at": datetime.combine(day, time(19), IST),
            "is_backfill": False,
            "spec": SPEC,
            "expected_return": 0.02 if chance >= 0.5 else -0.02,
            "prob_positive": chance,
            "prob_target": 0.4,
            "prob_loss": 0.2,
            "round_trip_cost": 0.002,
            "reference_close": 100.0,
            "median_turnover": 1e9,
            "daily_volatility": 0.015,
            "regime": "up_calm",
            "model_id": model,
            "model_status": ModelStatus.EXPERIMENTAL,
            "data_kind": DataKind.SAMPLE,
            "data_fingerprint": "0" * 64,
            **changed,
        }
    )


async def model(client: Client, name: str = "m1", stage: str = "active", **changed: Any) -> None:
    now = datetime.now(UTC)
    async with client.services.sessions.begin() as session:
        await session.execute(
            insert(ModelRow).values(
                **{
                    "id": name,
                    "artifact_hash": "0" * 64,
                    "spec": SPEC.key,
                    "horizon": 5,
                    "is_sample": True,
                    "feature_version": "f",
                    "data_version": "d",
                    "code_version": "c",
                    "train_start": date(2024, 1, 1),
                    "train_end": date(2026, 6, 30),
                    "scores": {"bearish_tested": True},
                    "approved": stage == "active",
                    "created_at": now,
                    "stage": stage,
                    "stage_by": "Asha",
                    "stage_reason": "Test",
                    "stage_at": now,
                    **changed,
                }
            )
        )


async def save(
    client: Client, *said: Forecast | NoForecast, reason: str | None = None, late: bool = False
) -> None:
    async with client.services.sessions.begin() as session:
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(
                text("ALTER TABLE forecasts DISABLE TRIGGER forecasts_before_the_result")
            )
        else:
            await session.execute(text("DROP TRIGGER IF EXISTS forecasts_before_the_result"))
        first = (await session.scalar(text("SELECT coalesce(max(seq), 0) FROM forecasts"))) + 1
        rows = []
        for seq, one in enumerate(said, first):
            refused = isinstance(one, NoForecast)
            decision = "none" if refused else "rejected" if reason else "accepted"
            rows.append(
                {
                    "seq": seq,
                    "id": one.forecast_id,
                    "instrument_id": one.instrument_id,
                    "model_version": one.model_id,
                    "decision": decision,
                    "made_at": one.created_at,
                    "recorded_at": one.created_at,
                    "base_day": one.as_of_session,
                    "target_day": move(one.as_of_session, one.spec.horizon),
                    "late": late,
                    "is_sample": one.data_kind is DataKind.SAMPLE,
                    "horizon": one.spec.horizon,
                    "input_hash": "0" * 64,
                    "stage": "active",
                    "reason": one.reason if refused else reason,
                    "payload": one.model_dump_json(),
                    "previous_hash": "",
                    "hash": "",
                }
            )
        await session.execute(insert(ForecastRow), rows)


async def past(client: Client, days: int, chance: float = 0.6, model: str = "m1") -> int:
    """Forecasts for ten stocks on each of ``days`` days that are over. Returns how many rose."""
    said = [
        say(symbol, move(LAST_SESSION, -5 - back), chance, model)
        for back in range(days)
        for symbol in SYMBOLS[:10]
    ]
    await save(client, *said)
    return sum(actual(f.instrument_id[4:], f.as_of_session) > 0 for f in said)


async def get(client: Client, path: str) -> Any:
    reply = await client.get(f"/api/v1/forecasts{path}")
    assert reply.status_code == 200, reply.text
    assert not FORBIDDEN.search(reply.text)
    return reply.json()


# --- the API ----------------------------------------------------------------------------------


async def test_a_forecast_comes_with_its_track_record(client: Client) -> None:
    await model(client)
    rose = await past(client, 12)
    now = say(STOCK, LAST_SESSION, 0.1 + 0.2 + 0.273)
    await save(client, now)
    found = await get(client, f"/stocks/{STOCK}")
    (forecast,), (its_model,) = found["forecasts"], found["models"]
    assert forecast["probability"] == now.prob_positive  # to the last digit
    assert (forecast["horizon"], forecast["as_of"]) == (5, LAST_SESSION.isoformat())
    assert datetime.fromisoformat(forecast["made_at"]) == now.created_at
    assert forecast["model_id"] == its_model["id"] == "m1"
    assert (forecast["result"], forecast["actual_return"]) == ("waiting", None)
    assert forecast["model_retired"] is False
    assert forecast["synthetic"] is its_model["synthetic"] is found["synthetic"] is True
    record = its_model["track_record"]
    assert (record["finished"], record["right"], record["waiting"]) == (120, rose, 1)
    assert record["right_share"] == record["gain_share"] == pytest.approx(rose / 120)
    assert (record["sessions"], record["needed"], record["enough"]) == (12, 100, True)
    (group,) = record["calibration"]
    assert (group["low"], group["high"], group["forecasts"]) == (0.6, 0.7, 120)
    assert group["gain_low"] < group["gain_share"] < group["gain_high"]


async def test_a_model_shows_its_test_apart_from_its_record(client: Client) -> None:
    picks = {"mean": -0.002, "low": -0.006, "high": 0.001}
    scores = {
        "test_sessions": 312,
        "comparison": {"lightgbm": {"net_per_period": picks}, "momentum": {}},
        "failed_checks": ["real_data", "ranks_stocks"],
    }
    await model(client, scores=scores)
    await save(client, say(STOCK, LAST_SESSION, 0.6))
    (its_model,) = (await get(client, f"/stocks/{STOCK}"))["models"]
    assert its_model["test"] == {
        "sessions": 312,
        "net_per_period": -0.002,
        "low": -0.006,
        "high": 0.001,
        "failed_checks": 2,
    }
    assert its_model["track_record"]["finished"] == 0
    async with client.services.sessions.begin() as session:
        await session.execute(update(ModelRow).values(scores={}))
    assert (await get(client, f"/stocks/{STOCK}"))["models"][0]["test"] is None


async def test_a_forecast_says_what_weighed_in_it(client: Client) -> None:
    await model(client)
    weighed = (
        FeatureWeight(name="rank_ret_20", weight=0.31),
        FeatureWeight(name="market_vol_20", weight=-0.12),
    )
    await save(
        client,
        say(STOCK, LAST_SESSION, 0.6, top_features=weighed),
        say(SYMBOLS[1], LAST_SESSION, 0.6),
    )
    (forecast,) = (await get(client, f"/stocks/{STOCK}"))["forecasts"]
    assert forecast["reasons"] == [
        {
            "measure": "The price change over 20 sessions, against other stocks",
            "effect": "raised",
        },
        {"measure": "How much the whole market swings from day to day", "effect": "lowered"},
    ]
    assert (await get(client, f"/stocks/{SYMBOLS[1]}"))["forecasts"][0]["reasons"] == []


async def test_the_track_record_is_too_short_below_100(client: Client) -> None:
    await model(client)
    await past(client, 9)
    days = [move(LAST_SESSION, -20 - n) for n in range(10)]
    await save(client, *(say(STOCK, day, 0.6) for day in days[:9]))
    path = f"/stocks/{STOCK}"
    record = (await get(client, path))["models"][0]["track_record"]
    assert (record["finished"], record["enough"]) == (99, False)
    await save(client, say(STOCK, days[9], 0.6))  # a new forecast is counted at once
    record = (await get(client, path))["models"][0]["track_record"]
    assert (record["finished"], record["enough"]) == (NEEDED, True)


async def test_a_new_session_brings_new_results(client: Client) -> None:
    await model(client)
    await save(client, say(STOCK, move(LAST_SESSION, -4), 0.6))
    path = f"/stocks/{STOCK}/history"
    assert (await get(client, path))["forecasts"][0]["result"] == "waiting"
    PROVIDER.next_session()
    assert (await get(client, path))["forecasts"][0]["result"] in ("right", "wrong")


async def test_a_retired_model_is_marked(client: Client) -> None:
    await model(client)
    await save(client, say(STOCK, LAST_SESSION, 0.6))
    async with client.services.sessions.begin() as session:
        await session.execute(update(ModelRow).values(stage="retired"))
    found = await get(client, f"/stocks/{STOCK}")
    assert found["forecasts"][0]["model_retired"] is True
    assert found["models"][0]["stage"] == "retired"
    history = await get(client, f"/stocks/{STOCK}/history")
    assert history["forecasts"][0]["model_retired"] is True
    # It is not ranked unless asked for, and then it says what it is.
    rankings = await get(client, "/rankings")
    assert (rankings["held_back"], rankings["bullish"]) == (True, [])
    asked = await get(client, "/rankings?allow_experimental=true")
    assert asked["model"]["stage"] == "retired"
    assert asked["bullish"][0]["forecast"]["model_retired"] is True

    # The model that replaces it comes first, also with an older forecast.
    await model(client, "m2")
    await save(client, say(STOCK, move(LAST_SESSION, -1), 0.7, "m2"))
    assert [f["model_id"] for f in (await get(client, f"/stocks/{STOCK}"))["forecasts"]] == ["m2"]
    history = await get(client, f"/stocks/{STOCK}/history")
    assert {f["model_id"]: f["model_retired"] for f in history["forecasts"]} == {
        "m1": True,
        "m2": False,
    }


async def test_history_says_what_followed(client: Client) -> None:
    await model(client)
    old, older = move(LAST_SESSION, -5), move(LAST_SESSION, -6)
    await save(client, say(STOCK, older, 0.4), reason="direction_unclear")
    await save(client, say(STOCK, old, 0.6), say(STOCK, LAST_SESSION, 0.55))
    waiting, first, second = (await get(client, f"/stocks/{STOCK}/history"))["forecasts"]
    assert waiting["result"] == "waiting"
    for shown, day, rises in ((first, old, True), (second, older, False)):
        change = actual(STOCK, day)
        assert shown["as_of"] == day.isoformat()
        assert shown["actual_return"] == pytest.approx(change)
        assert shown["result"] == ("right" if (change > 0) is rises else "wrong")
    assert second["left_out"] == "direction_unclear"
    assert len((await get(client, f"/stocks/{STOCK}/history?limit=1"))["forecasts"]) == 1


async def test_rankings(client: Client) -> None:
    await model(client)
    up, higher, down, unclear, quiet = SYMBOLS[:5]
    await save(client, say(up, move(LAST_SESSION, -1), 0.9))  # the day before is not ranked
    await save(
        client,
        say(up, LAST_SESSION, 0.6),
        say(higher, LAST_SESSION, 0.7, expected_return=0.05),
        say(down, LAST_SESSION, 0.3),
    )
    await save(client, say(unclear, LAST_SESSION, 0.5), reason="direction_unclear")
    await save(client, refused(quiet))
    found = await get(client, "/rankings?horizon=5")
    assert [r["forecast"]["symbol"] for r in found["bullish"]] == [higher, up]
    assert [r["rank"] for r in found["bullish"]] == [1, 2]
    assert [r["forecast"]["symbol"] for r in found["bearish"]] == [down]
    assert (found["considered"], found["without_forecast"]) == (4, 1)
    assert found["left_out"] == {"direction_unclear": 1}
    assert found["as_of"] == LAST_SESSION.isoformat()
    assert found["model"]["track_record"]["finished"] == 0

    async with client.services.sessions.begin() as session:
        await session.execute(update(ModelRow).values(scores={}))
    found = await get(client, "/rankings?horizon=5")
    assert (found["bearish_tested"], found["bearish"], len(found["bullish"])) == (False, [], 2)
    empty = await get(client, "/rankings?horizon=20")
    assert (empty["model"], empty["bullish"], empty["as_of"]) == (None, [], None)


def refused(symbol: str) -> NoForecast:
    said = say(symbol, LAST_SESSION, 0.5).model_dump(include=set(NoForecast.model_fields))
    return NoForecast(**said, reason=f"no trade on {LAST_SESSION}")


async def test_a_stock_without_a_forecast(client: Client) -> None:
    empty = await get(client, f"/stocks/{STOCK}")
    assert (empty["forecasts"], empty["without"], empty["models"]) == ([], [], [])
    await model(client)
    await save(client, say(STOCK, move(LAST_SESSION, -1), 0.6))
    await save(client, refused(STOCK))
    found = await get(client, f"/stocks/{STOCK}")
    # Not yesterday's number: the newest answer is that there is none.
    assert found["forecasts"] == []
    assert found["without"][0]["reason"] == f"no trade on {LAST_SESSION}"
    for path in ("", "/history"):
        reply = await client.get(f"/api/v1/forecasts/stocks/NOSUCH{path}")
        assert (reply.status_code, reply.json()["error"]["code"]) == (404, "unknown_symbol")
    assert (await client.get("/api/v1/forecasts/rankings?horizon=0")).status_code == 422


async def test_forecasts_of_real_prices_never_mix_with_sample_ones(client: Client) -> None:
    await model(client, "real", is_sample=False)
    await save(client, say(STOCK, LAST_SESSION, 0.6, "real", data_kind=DataKind.REAL))
    assert (await get(client, f"/stocks/{STOCK}"))["forecasts"] == []
    assert (await get(client, "/rankings"))["model"] is None


# --- the track record itself -------------------------------------------------------------------


def saved(number: int, chance: float, target: date, late: bool = False) -> Saved:
    return Saved(str(number), f"NSE:{STOCK}", target, target, late, chance, 5, 0.03, 0.03)


def test_only_fair_forecasts_with_a_result_count() -> None:
    day = date(2026, 12, 1)
    said = [
        saved(1, 0.6, day),  # said a gain, and it came
        saved(2, 0.6, day),
        saved(3, 0.4, day),  # said none, and none came
        saved(4, 0.7, day),  # nobody could buy it
        saved(5, 0.7, day + timedelta(days=9)),
        saved(6, 0.9, day, late=True),
    ]
    found = {"1": 0.02, "2": -0.01, "3": 0.0, "6": 0.05}
    record = summarise(said, found, day)
    assert (record.finished, record.right) == (3, 2)
    assert (record.without_result, record.waiting, record.late) == (1, 1, 1)
    assert record.gain_share == pytest.approx(1 / 3)
    assert [(g.low, g.forecasts) for g in record.calibration] == [(0.4, 1), (0.6, 2)]


def test_no_result_is_made_up() -> None:
    ended = move(LAST_SESSION, -5)
    unknown = Saved("1", "NSE:GONE", ended, LAST_SESSION, False, 0.6, 5, 0.03, 0.03)
    too_old = Saved("2", f"NSE:{STOCK}", date(2001, 1, 1), ended, False, 0.6, 5, 0.03, 0.03)
    fine = Saved("3", f"NSE:{STOCK}", ended, LAST_SESSION, False, 0.6, 5, 0.03, 0.03)
    assert results([unknown, too_old, fine], PROVIDER) == {"3": pytest.approx(actual(STOCK, ended))}


class RealPrices(DemoProvider):
    """The sample prices, passed off as real ones."""

    synthetic = False

    def meta(self) -> DataMeta:
        return super().meta().model_copy(update={"synthetic": False})


def test_real_prices_are_checked_against_the_calendar(monkeypatch: pytest.MonkeyPatch) -> None:
    prices = RealPrices(end=LAST_SESSION)
    ended = move(LAST_SESSION, -5)
    one = Saved("1", f"NSE:{STOCK}", ended, LAST_SESSION, False, 0.6, 5, 0.03, 0.03)
    assert results([one], prices) == {"1": pytest.approx(actual(STOCK, ended))}
    # A stock that stopped trading has no result, and the others keep theirs.
    panel = {name: frame.copy() for name, frame in CLOSES.items()}
    for frame in panel.values():
        frame.loc[str(move(ended, 1)) :, SYMBOLS[1]] = float("nan")
    monkeypatch.setattr(prices, "_panel", lambda: panel)
    gone = Saved("2", f"NSE:{SYMBOLS[1]}", ended, LAST_SESSION, False, 0.6, 5, 0.03, 0.03)
    assert results([one, gone], prices).keys() == {"1"}
    # A whole session without prices: then nothing is said, instead of something wrong.
    for frame in panel.values():
        frame.loc[str(move(ended, 2))] = float("nan")
    assert results([one], prices) == {}


async def test_a_missing_library_stops_the_forecasts_only(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    await model(client)
    await save(client, say(STOCK, move(LAST_SESSION, -5), 0.6))
    monkeypatch.setattr(builtins, "__import__", _no_lightgbm)
    reply = await client.get(f"/api/v1/forecasts/stocks/{STOCK}")
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, "unavailable")
    assert (await client.get("/api/v1/market/overview")).status_code == 200


_import = __import__


def _no_lightgbm(name: str, *rest: Any) -> Any:
    if name.startswith("harness_prediction"):
        raise OSError("libomp.dylib is missing")
    return _import(name, *rest)


# --- the chat ---------------------------------------------------------------------------------


async def test_the_tool_keeps_the_contract(client: Client) -> None:
    await model(client, stage="shadow")
    await save(client, say(STOCK, move(LAST_SESSION, -5), 0.6), say(STOCK, LAST_SESSION, 0.573))
    result = await assert_tool_contract(
        client.services.registry.get("get_stock_forecast"), {"symbol": STOCK}
    )
    assert f"{STOCK} over 5 sessions: 57.3% chance of a gain" in result.summary
    assert "Model m1 (on trial, not proven), made 2026-12-18 19:00 IST." in result.summary
    assert "The track record is too short to judge it" in result.summary
    (said,) = result.data["forecasts"]
    assert (said["model"], said["past_forecasts"]) == ("m1", 1)
    assert said["probability"] == 0.573
    assert result.synthetic
    assert not FORBIDDEN.search(result.model_dump_json())


async def test_with_real_prices_the_chat_gives_no_figure_of_a_model_on_trial(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with connect() as client:
        monkeypatch.setattr(type(client.services.provider), "synthetic", False)
        real = {"is_sample": False}
        await model(client, "m1", stage="shadow", **real)
        await save(client, say(STOCK, LAST_SESSION, 0.573, data_kind="real"))
        tool = client.services.registry.get("get_stock_forecast")
        held = await tool.handler(tool.input_model(symbol=STOCK))
        assert held.data["forecasts"] == []
        assert held.data["held_back"] == [{"horizon": 5, "model_stage": "shadow"}]
        assert "57" not in held.model_dump_json() and "figures are left out" in held.summary
        said = "".join(d["text"] for k, d in await client.ask(f"/forecast {STOCK}") if k == "token")
        assert "not approved for use" in said and "57" not in said

        await model(client, "m2", **real)
        await save(client, say(STOCK, LAST_SESSION, 0.573, "m2", data_kind="real"))
        assert "57.3%" in (await tool.handler(tool.input_model(symbol=STOCK))).summary


async def test_research_cites_the_saved_forecast_and_a_backtest(client: Client) -> None:
    await model(client, stage="shadow")
    await save(client, say(STOCK, LAST_SESSION, 0.573))
    research = client.services.research.service
    run, _ = await research.start(STOCK)
    async with asyncio.timeout(60):
        while (done := await research.store.get(run.id)) and not done.status.finished:  # noqa: ASYNC110 (the store has no event)
            await asyncio.sleep(0.1)
    assert done and done.report
    cited = {source for claim in done.report.claims for source in claim.sources}
    assert {"strategy-1", "forecast-unproven-5"} <= cited
    assert any("m1 is not proven" in warning for warning in done.report.warnings)
    said = [claim.text for claim in done.report.claims if claim.agent == "forecast"]
    assert len(said) == 2 and not any("57.3" in text for text in said)  # a report gives no odds


async def test_the_command_works_without_a_key(client: Client) -> None:
    async def answer(message: str) -> str:
        return "".join(d["text"] for kind, d in await client.ask(message) if kind == "token")

    assert f"No forecast is saved for {STOCK}." in await answer(f"/forecast {STOCK}")
    await model(client)
    await save(client, say(STOCK, LAST_SESSION, 0.573))
    said = await answer(f"/forecast {STOCK.lower()}")
    assert "57.3% chance of a gain" in said
    assert "has no track record" in said
    assert "synthetic demo data" in said
    assert "Bullish: " + STOCK in await answer("/forecast")
    assert "There is no stock called NOSUCH" in await answer("/forecast NOSUCH")


async def test_the_chat_ranks_only_what_passed(client: Client) -> None:
    async def answer(message: str) -> str:
        return "".join(d["text"] for kind, d in await client.ask(message) if kind == "token")

    question = "Which stocks does the model expect to rise?"
    assert "No forecast is saved for the next 5 sessions." in await answer(question)
    await model(client, stage="shadow")
    up, down, unclear = SYMBOLS[:3]
    await save(client, say(unclear, LAST_SESSION, 0.5), reason="direction_unclear")
    said = await answer(question)
    assert "No stock passed" in said and unclear not in said
    await save(client, say(up, LAST_SESSION, 0.62), say(down, LAST_SESSION, 0.31))
    said = await answer(question)
    assert f"Expected to rise: **{up}** (62% chance of a gain)" in said
    assert f"Expected to fall: **{down}** (31% chance of a gain)" in said
    assert unclear not in said
    assert "not proven" in said and "has no track record" in said
    await assert_tool_contract(
        client.services.registry.get("get_forecast_rankings"), {"horizon": 5}
    )


async def test_each_horizon_keeps_the_record_of_its_own_model(client: Client) -> None:
    await model(client)
    await past(client, 11)
    month = ForecastSpec(horizon=20, target=0.08, loss=0.06)
    await model(client, "m20", spec=month.key, horizon=20)
    far = Forecast.make_id("m20", f"NSE:{STOCK}", LAST_SESSION, month)
    await save(
        client,
        say(STOCK, LAST_SESSION, 0.6),
        say(STOCK, LAST_SESSION, 0.55, "m20", spec=month, forecast_id=far),
    )
    events = await client.ask(f"Is there a forecast for {STOCK}?")
    said = "".join(d["text"] for kind, d in events if kind == "token")
    (week,) = re.findall(r"- \*\*Next 5 sessions\*\*.*", said)
    (later,) = re.findall(r"- \*\*Next 20 sessions\*\*.*", said)
    assert "of its 110 finished forecasts were right" in week
    assert "no track record" in later and "110" not in later


async def test_the_service_says_how_far_the_models_are(client: Client) -> None:
    async def health() -> tuple[str, str]:
        found = (await client.get("/api/v1/services")).json()["services"]
        (one,) = (s for s in found if s["name"] == "forecasts")
        return one["health"], one["detail"]

    waiting, why = await health()
    assert waiting == "not_configured" and "the training hasn't begun" in why
    await model(client, stage="shadow")
    assert (await health())[0] == "degraded"
    await model(client, "m2")
    assert (await health())[0] == "ok"


async def ask(connect: Connect, *words: str, question: str = "Will it rise?") -> str:
    call = Step("", ("get_stock_forecast", {"symbol": STOCK}))
    async with connect(model=ScriptedModel(steps=[call, Step(" ".join(words))])) as client:
        await model(client)
        await past(client, 1)
        await save(client, say(STOCK, LAST_SESSION, 0.573))
        events = await client.ask(question)
    assert events[-1][0] == "done", json.dumps(events[-1])
    return "".join(d["text"] for kind, d in events if kind == "token")


async def test_the_answer_ends_with_a_track_record_the_model_left_out(connect: Connect) -> None:
    said = await ask(connect, "It has a 57.3% chance of a gain.")
    assert "The track record is too short to judge it" in said
    assert "Correction" not in said


async def test_an_invented_chance_is_never_sent(connect: Connect) -> None:
    said = await ask(connect, "I think the chance is 82%, so it will likely rise.")
    assert "82" not in said and "it gave a chance that no tool result holds" in said


async def test_a_ranking_without_its_record_gets_it_added(connect: Connect) -> None:
    call = Step("", ("get_forecast_rankings", {"horizon": 5}))
    answer = Step(f"{STOCK} has a 57.3% chance of a gain, in this demo.")
    async with connect(model=ScriptedModel(steps=[call, answer])) as client:
        await model(client)
        await past(client, 1)
        await save(client, say(STOCK, LAST_SESSION, 0.573))
        events = await client.ask("Which stocks may rise?")
    said = "".join(d["text"] for kind, d in events if kind == "token")
    assert "The track record is too short to judge it" in said
    assert "Correction" not in said


def _held(**changed: Any) -> Any:
    from harness.tools import ToolResult

    forecast = {
        "probability": 0.573,
        "past_forecasts": 132,
        "past_right": 71,
        "track_record_long_enough": True,
        "track_record": "Track record: 71 of its 132 finished forecasts were right.",
        "model": "m1",
        "model_retired": False,
        **changed,
    }
    return ToolResult(summary="s", source="t", data={"forecasts": [forecast]})


def test_a_complete_answer_gets_nothing_added() -> None:
    whole = "It has a 57% chance of a gain. Of 132 finished forecasts, 71 were right."
    assert missing_words(whole, [], [_held()]) == []
    # Figures that are no chance, that the person wrote, or that no one means as a forecast.
    assert missing_words("It fell 2.5% today.", [], []) == []
    assert missing_words("I can't confirm a 70% chance.", ["Is it 70%?"], []) == []
    assert missing_words("Nothing is 100% likely.", [], []) == []


@pytest.mark.parametrize(
    ("text", "changed", "added"),
    [
        ("A 57.3% chance.", {}, "Track record: 71 of its 132"),
        ("A 57.3% chance; 71 of 132 were right.", {"model_retired": True}, "m1 is retired"),
        ("A 58% chance.", {}, "no tool here gave 58%"),
        ("It will probably rise 12 percent.", {}, "no tool here gave 12%"),
    ],
)
def test_what_is_missing_is_added(text: str, changed: dict[str, Any], added: str) -> None:
    assert added in " ".join(missing_words(text, [], [_held(**changed)]))
