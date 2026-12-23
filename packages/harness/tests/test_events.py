"""The event catalogue: every event is described, readable, and can't change under its consumers."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest
from harness.events import EVENTS, EventEnvelope, Payload, UnknownEventError, parse
from harness.events import catalogue as c
from harness.events.examples import EXAMPLES
from harness.events.export import breaking_changes, main, problems, schema, write
from pydantic import ValidationError

DOCS = Path(__file__).parents[3] / "docs" / "events"
SCHEMAS = {kind: schema(kind) for kind in EVENTS}
EXPORT = "run: uv run --all-packages python -m harness.events.export docs/events"


def committed(kind: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DOCS / "examples" / f"{kind}.json").read_text("utf-8"))
    return data


def test_the_catalogue_has_every_planned_event() -> None:
    orders = (
        "initialized denied submitted accepted partially_filled filled cancel_pending canceled "
        "rejected expired unknown"
    )
    others = (
        "ledger.posted position.changed trading_state.changed limits.changed quote.updated "
        "bar.closed bar.corrected feed.stale feed.recovered forecast.created alert.raised "
        "research.finished job.failed"
    )
    names = [f"order.{name}" for name in orders.split()] + others.split()
    assert {f"{name}.v1" for name in names} <= EVENTS.keys()
    assert EXAMPLES.keys() == EVENTS.keys()


# --- the committed files ----------------------------------------------------------------------


def test_no_published_event_changed_without_a_new_version() -> None:
    assert problems(DOCS, SCHEMAS) == []


def test_the_committed_files_are_what_the_code_makes(tmp_path: Path) -> None:
    write(tmp_path)
    for folder in ("schemas", "examples"):
        made = {file.name: file.read_text("utf-8") for file in (tmp_path / folder).iterdir()}
        kept = {file.name: file.read_text("utf-8") for file in (DOCS / folder).iterdir()}
        assert kept == made, EXPORT


@pytest.mark.parametrize("kind", EVENTS)
def test_an_example_survives_the_round_trip(kind: str) -> None:
    raw = committed(kind)
    event = parse(raw)
    assert type(event.payload) is EVENTS[kind]
    assert event == EXAMPLES[kind]
    assert parse(event.model_dump_json()) == event
    assert json.loads(event.model_dump_json()) == raw


@pytest.mark.parametrize("kind", EVENTS)
def test_money_is_text_in_the_examples(kind: str) -> None:
    raw = committed(kind)

    def check(value: Any, text: Any, name: str) -> None:
        if isinstance(value, dict):
            for key in value:
                check(value[key], text[key], key)
        elif isinstance(value, tuple):
            for one, other in zip(value, text, strict=True):
                check(one, other, name)
        elif isinstance(value, Decimal):
            assert isinstance(text, str), name
        elif isinstance(text, float):
            assert name in ("probability", "threshold_return")

    check(parse(raw).model_dump(), raw, kind)


# --- what counts as a change that breaks consumers --------------------------------------------


def changed(kind: str, change: Any) -> list[str]:
    new = copy.deepcopy(SCHEMAS)
    change(new[kind], new[kind]["$defs"][EVENTS[kind].__name__])
    return breaking_changes(SCHEMAS[kind], new[kind])


def test_only_a_new_optional_field_keeps_the_version() -> None:
    def add_optional(_: Any, payload: Any) -> None:
        payload["properties"]["venue"] = {"type": "string", "default": ""}

    def reword(_: Any, payload: Any) -> None:
        payload["description"] = "Other words."
        payload["properties"]["title"]["title"] = "Headline"

    assert changed("order.accepted.v1", add_optional) == []
    assert changed("alert.raised.v1", reword) == []


@pytest.mark.parametrize(
    "change",
    [
        lambda _, payload: payload["properties"].pop("title"),
        lambda _, payload: payload["properties"].pop("instrument_id"),  # an optional one
        lambda _, payload: payload["required"].append("instrument_id"),
        lambda _, payload: payload["required"].remove("body"),
        lambda _, payload: payload["properties"]["title"].update(type="integer"),
        lambda _, payload: payload["properties"]["title"].pop("minLength"),
        lambda _, payload: payload["properties"]["severity"]["enum"].append("urgent"),
        lambda whole, _: whole["properties"].pop("trace_id"),
    ],
)
def test_any_other_change_needs_a_new_version(change: Any) -> None:
    assert changed("alert.raised.v1", change)


def test_the_export_refuses_a_model_that_lost_a_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path)
    file = tmp_path / "schemas" / "order.accepted.v1.json"
    before = file.read_text("utf-8")

    class OrderAccepted(Payload):
        event_type: ClassVar[str] = "order.accepted.v1"

    monkeypatch.setitem(EVENTS, "order.accepted.v1", OrderAccepted)  # type: ignore[arg-type]
    assert main([str(tmp_path)]) == 1
    assert "order_id was removed" in capsys.readouterr().out
    assert file.read_text("utf-8") == before


def test_an_event_that_disappears_is_noticed() -> None:
    fewer = {kind: made for kind, made in SCHEMAS.items() if kind != "feed.stale.v1"}
    assert any("feed.stale.v1 is gone" in problem for problem in problems(DOCS, fewer))


# --- reading an event -------------------------------------------------------------------------


@pytest.mark.parametrize("kind", EVENTS)
def test_a_field_from_a_newer_sender_is_ignored(kind: str) -> None:
    raw = committed(kind)
    raw["added_later"] = raw["payload"]["added_later"] = 1
    assert parse(raw) == EXAMPLES[kind]


def test_an_unknown_type_is_told_apart_from_a_broken_event() -> None:
    raw = committed("order.accepted.v1")
    with pytest.raises(UnknownEventError):
        parse({**raw, "type": "order.accepted.v9"})
    for broken in ("[]", "{}", "not json", '{"type": 1}', json.dumps({**raw, "payload": {}})):
        with pytest.raises(ValueError):
            parse(broken)


@pytest.mark.parametrize(
    "wrong",
    [
        {"sequence": 0},
        {"producer": "someone"},
        {"occurred_at": "2026-12-22T10:01:00"},
        {"event_id": "1"},
        {"stream_key": ""},
        {"trace_id": ""},
    ],
)
def test_the_envelope_refuses_nonsense(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parse({**committed("order.accepted.v1"), **wrong})


def test_the_type_must_be_the_payloads_own() -> None:
    fields = dict(EXAMPLES["order.accepted.v1"])
    with pytest.raises(ValidationError, match="doesn't go with"):
        EventEnvelope[c.OrderAccepted](**{**fields, "type": "order.filled.v1"})
    # Without the payload's class every field of it would be dropped without a word.
    with pytest.raises(ValidationError, match="doesn't go with"):
        EventEnvelope.model_validate(committed("order.accepted.v1"))


def test_a_payload_is_written_in_full_when_its_class_is_not_named() -> None:
    known = EXAMPLES["order.filled.v1"]
    assert json.loads(EventEnvelope(**dict(known)).model_dump_json()) == committed(known.type)


def test_a_price_from_a_float_is_refused() -> None:
    raw = committed("order.filled.v1")
    raw["payload"]["price"] = 1500.05
    with pytest.raises(ValidationError):
        parse(raw)


def test_a_ledger_event_must_balance() -> None:
    raw = committed("ledger.posted.v1")
    raw["payload"]["lines"][0]["amount"] = "90000.01"
    with pytest.raises(ValidationError, match="sum to zero"):
        parse(raw)
