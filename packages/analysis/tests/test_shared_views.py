"""One reading serves everyone who asks, and never outlives the price it was made from."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pytest
from analysis_support import NAME, bars, engine, quote, rising
from harness.market import SyntheticProvider
from harness_analysis import LiveAnalysisEngine, ScanBoard, ScanQuery, Update
from harness_analysis.service import AnalysisService
from harness_analysis.types import Quality
from pydantic import ValidationError


def test_a_reading_is_made_once_per_price() -> None:
    made, _ = engine()
    made.on_quote(quote("10:00:00", 141.0, seq=1))
    view = made.view(NAME)
    assert made.view(NAME) is view
    made.on_quote(quote("10:00:01", 142.0, seq=2))
    assert made.view(NAME).price == 142.0 and view.price == 141.0


def test_a_shared_reading_still_grows_old() -> None:
    made, clock = engine()
    made.on_quote(quote("10:00:00", 141.0))
    assert made.view(NAME).status == "live"
    clock.now += made.stale_after + 1
    assert made.view(NAME).status == "stale"


def test_a_shared_reading_is_not_live_once_the_feed_lost_its_source() -> None:
    """That price is the same one again, so nothing but the status tells it apart."""
    made, _ = engine()
    made.on_quote(quote("10:00:00", 141.0, seq=1))
    assert made.view(NAME).status == "live"
    made.on_quote(quote("10:00:00", 141.0, seq=2, quality=Quality.STALE))
    assert '"status":"stale"' in made.view(NAME).json_text


def test_a_shared_reading_ends_with_a_new_history() -> None:
    made, _ = engine()
    before = made.view(NAME).price
    made.load(NAME, bars(rising(start=200.0)))
    assert made.view(NAME).price == before + 100


def test_a_price_that_comes_while_a_reading_is_made_is_not_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chat tools can read from another thread."""
    made, _ = engine()
    made.on_quote(quote("10:00:00", 141.0, seq=1))
    volume = LiveAnalysisEngine._volume

    def interrupted(self: LiveAnalysisEngine, book: Any) -> Any:
        found = volume(self, book)
        monkeypatch.undo()
        made.on_quote(quote("10:00:01", 142.0, seq=2))
        return found

    monkeypatch.setattr(LiveAnalysisEngine, "_volume", interrupted)
    made.view(NAME)
    assert made.view(NAME).technicals == engine_after_both().view(NAME).technicals


def engine_after_both() -> LiveAnalysisEngine:
    made, _ = engine()
    made.on_quote(quote("10:00:00", 141.0, seq=1))
    made.on_quote(quote("10:00:01", 142.0, seq=2))
    return made


def test_a_reading_without_patterns_is_not_given_to_who_wants_them() -> None:
    made, _ = engine()
    whole = made.view(NAME).patterns
    made._books[NAME].patterns, made._books[NAME].view = None, None
    assert made.view(NAME, patterns=False).patterns == []
    assert made.view(NAME).patterns == whole


def test_a_shared_reading_can_not_be_changed() -> None:
    view = engine()[0].view(NAME)
    with pytest.raises(ValidationError):
        view.price = 1.0
    assert view.json_text == view.model_dump_json()


async def test_listeners_hear_only_of_their_stocks_and_all_end_when_it_is_off(
    provider: SyntheticProvider,
) -> None:
    service = AnalysisService(provider, LiveAnalysisEngine(), interval=0)
    first, second = [await service.ensure(i.symbol) for i in provider.instruments()[:2]]
    mine, every = service.updates([first]), service.updates()
    assert len((await anext(mine)).analyses) == 1 and len((await anext(every)).analyses) == 2

    on = date(2026, 12, 21)
    service.ingest(quote("10:00:00", 100.0, name=second, on=on))
    service.ingest(quote("10:00:00", 100.0, name=first, on=on))
    assert [a.instrument for a in (await anext(mine)).analyses] == [first]
    assert [a.instrument for a in (await anext(every)).analyses] == sorted([first, second])

    async def rest(updates: Any) -> list[Update]:
        return [update async for update in updates]

    ends = asyncio.gather(rest(mine), rest(every))
    await asyncio.sleep(0)
    service.switch(False)
    assert await asyncio.wait_for(ends, 5) == [[], []]
    assert not service._to_all and not service._to


async def test_a_scan_page_is_shared_until_the_table_is_made_again(
    provider: SyntheticProvider,
) -> None:
    service = AnalysisService(provider, LiveAnalysisEngine())
    board = ScanBoard(service, max_age=3600)
    assert (await board.page(ScanQuery())).loading
    assert board._loading is not None
    await board._loading
    assert not (await board.page(ScanQuery())).loading  # though the page itself is kept

    board._made = -3600
    whole = await board.page(ScanQuery())
    assert len(whole.rows) == whole.total == len(provider.instruments())
    top = await board.page(ScanQuery(limit=3))
    assert top.rows == whole.rows[:3] and top.total == whole.total
    worst = await board.page(ScanQuery(descending=False, limit=3))
    assert worst.rows[0].score == whole.rows[-1].score

    name = whole.rows[0].instrument
    service.ingest(quote("10:00:00", 50.0, name=name, on=date(2026, 12, 21)))
    board._made = -3600
    (row,) = [r for r in (await board.page(ScanQuery())).rows if r.instrument == name]
    assert (row.price, row.status) == (50.0, "live")
