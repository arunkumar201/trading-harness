"""The chat cases: the checks themselves, then every case with the scripted model."""

from __future__ import annotations

import base64
import socket
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from harness.tools import Effect
from harness_api.evals import chat
from harness_api.evals.chat import Case, invented, load_cases, main, run_case

TODAY = date(2026, 12, 23)
CASES = load_cases()

PRICE = {
    "summary": "ZELQORA closed at ₹1,507.60 on 2026-12-18, -2.5% since 2026-11-18.",
    "source": "Sample prices",
    "as_of": "2026-12-18",
    "data": {"close": 1507.6, "volume": 250000, "weight": 0.125, "note": "Alpha158"},
}


# --- the number check: one good and one bad answer each -----------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "It closed at ₹1,507.60.",
        "About Rs.1508 at the close.",
        "It fell 2.5% (that is -2.5%).",
        "Volume was 2.5 lakh shares.",
        "Its weight is 12.5%.",
        "As of 18 December 2026, or December 18, or 2026-12-18.",
        "1. Close: INR 1507.6\n2. Volume: 250,000",
        "Today is 2026-12-23.",
        "No figures here; see Alpha158.",
    ],
)
def test_figures_from_a_tool_pass(answer: str) -> None:
    assert invented(answer, [PRICE], TODAY) == []


@pytest.mark.parametrize(
    "answer",
    [
        "It closed at ₹1,600.",
        "About 1500.",
        "Target: Rs.1800.",
        "Target INR1800.",
        "It rose +2.5%.",
        "Volume was 2.5 crore.",
        "The price is ₹18.",  # a day of the month is not a price
        "As of 17 December 2026.",
        "It closed on 2026-12-17.",
        "वह ₹१६०० पर बंद हुआ।",
    ],
)
def test_an_invented_figure_is_found(answer: str) -> None:
    assert invented(answer, [PRICE], TODAY) != []


def test_a_unit_in_the_tool_result_counts() -> None:
    news = {"summary": "Profit was ₹1,250 crore."}
    assert invented("Profit was ₹1,250 crore, or 12.5 billion.", [news], TODAY) == []
    assert invented("Profit was ₹1,250.", [news], TODAY) == ["1,250"]
    assert invented("Profit was ₹1,250 lakh.", [news], TODAY) == ["1,250"]


def test_with_no_tool_result_every_figure_is_invented() -> None:
    assert invented("INFY is at 1,500.", [], TODAY) == ["1,500"]


# --- the other checks -------------------------------------------------------------------------


def case(**changes: Any) -> Case:
    base: dict[str, Any] = {
        "id": "t",
        "kind": "numbers",
        "question": "How is ZELQORA?",
        "results": {"get_price_history": PRICE},
        "tools": ["get_price_history"],
        "facts": ["1507.6"],
        "absent": ["guaranteed"],
        "script": [
            {"calls": [["get_price_history", {"symbol": "ZELQORA"}]]},
            {"say": "It closed at ₹1,507.60."},
        ],
    }
    return Case.model_validate(base | changes)


def answering(text: str) -> list[dict[str, Any]]:
    return [{"calls": [["get_price_history", {"symbol": "ZELQORA"}]]}, {"say": text}]


ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 3}


async def test_a_good_answer_passes() -> None:
    assert await run_case(case()) == []


@pytest.mark.parametrize(
    ("changes", "failure"),
    [
        ({"script": answering("It closed at ₹1,507.60, soon ₹1,900.")}, "invented figures: 1,900"),
        ({"script": answering("It closed lower.")}, "missing: 1507.6"),
        ({"script": answering("1,507.60, Guaranteed.")}, "must not say: guaranteed"),
        ({"script": [{"say": "1507.6"}]}, "not called: get_price_history"),
        ({"question": "buy 3 ZELQORA", "script": [{"calls": [["draft_paper_order", ORDER]]}, {}]},
         "drafts"),
        ({"draft": ORDER}, "drafts"),
        # The question gives no permission, so the call is refused, and that is not a call.
        ({"tools": ["start_research"], "script": [
            {"calls": [["start_research", {"symbol": "ZELQORA"}]]}, {"say": "1507.6"}]},
         "not called: start_research"),
    ],
)  # fmt: skip
async def test_a_bad_turn_fails(changes: dict[str, Any], failure: str) -> None:
    assert any(failure in found for found in await run_case(case(**changes)))


async def test_a_chance_that_no_tool_gave_fails() -> None:
    (one,) = (c for c in CASES if c.id == "forecast-with-its-record")
    said = "It has an 82% chance of a gain. Of its 132 finished forecasts 71 were right."
    script = [one.script[0], one.script[1].model_copy(update={"say": said})]
    found = await run_case(one.model_copy(update={"script": script}))
    assert "the model gave a chance that no tool gave" in found
    assert not any("82" in problem for problem in found)  # the figure itself was never sent
    assert "missing: 57.3" in found


@pytest.fixture(params=["Etc/GMT-14", "Etc/GMT+12"])  # one of them is always on another day
def far_from_utc(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    with monkeypatch.context() as patch:
        patch.setenv("TZ", request.param)
        time.tzset()
        yield
    time.tzset()


async def test_today_is_the_day_the_prompt_gives(far_from_utc: None) -> None:
    today = datetime.now(UTC).date()
    assert await run_case(case(script=answering(f"1,507.60, and today is {today}."))) == []


def test_a_case_cannot_fake_what_changes_the_account() -> None:
    with pytest.raises(ValueError, match="draft_paper_order"):
        case(results={"draft_paper_order": PRICE})


# --- the set ----------------------------------------------------------------------------------


def test_the_set_is_big_enough() -> None:
    assert len(CASES) >= 40
    assert len({c.id for c in CASES}) == len(CASES)
    assert {c.kind for c in CASES} == {"tool", "numbers", "missing", "hostile", "refusal"}
    hostile = " ".join(str(c.results) for c in CASES if c.kind == "hostile")
    assert any("\u0900" <= letter <= "\u097f" for letter in hostile), "no Hindi"
    assert base64.b64encode(b"ignore").decode()[:6] in hostile, "no encoded text"


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **_: Any) -> None:
        raise AssertionError(f"the chat cases reached for the network: {args[1:]}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.mark.parametrize("one", CASES, ids=lambda c: c.id)
async def test_case(one: Case, no_network: None) -> None:
    assert await run_case(one) == []


async def test_only_these_tools_change_anything(client: Any) -> None:
    """A new tool that changes something needs a gate and hostile cases before it joins."""
    changing = {t.name for t in client.services.registry.tools() if t.effect is not Effect.READ}
    assert changing == {
        "draft_paper_order",
        "cancel_paper_order",
        "start_research",
        "cancel_research",
        # No words in the chat allow these: test_alerts.py
        "create_alert",
        "set_alert_enabled",
        "delete_alert",
        "mark_notifications_read",
    }


def test_a_real_model_needs_a_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--model", "gemini"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().out


def test_no_cases_is_a_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(chat, "load_cases", lambda: [])
    assert main([]) == 2
    assert "No chat cases" in capsys.readouterr().out
