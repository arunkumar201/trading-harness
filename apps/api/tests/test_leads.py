from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from api_support import Connect
from harness_analysis.leads import Lead, LeadDay
from harness_api.db import LeadDayRow
from pydantic import ValidationError
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError

RELIANCE = Lead(
    instrument_id="NSE:RELIANCE",
    rank=1,
    rules=("breakout",),
    reasons=("Closed over its 20-day high.",),
    against=("It has risen for five days.",),
    close=Decimal("100.50"),
    invalid_below=Decimal("95"),
)


def a_day(day: date, *leads: Lead) -> LeadDay:
    return LeadDay(day=day, synthetic=True, leads=leads)


def test_a_lead_needs_reasons_and_a_price_under_the_close() -> None:
    for wrong in ({"invalid_below": Decimal("101")}, {"reasons": ()}, {"against": ()}):
        with pytest.raises(ValidationError):
            Lead.model_validate(RELIANCE.model_dump() | wrong)
    with pytest.raises(ValidationError):
        a_day(date(2026, 12, 23), RELIANCE.model_copy(update={"rank": 2}))


async def test_a_saved_day_is_read_back_and_never_changed(connect: Connect) -> None:
    async with connect() as client:
        empty = (await client.get("/api/v1/leads")).json()
        assert (empty["day"], empty["leads"], empty["synthetic"]) == (None, [], True)

        store = client.services.leads
        assert await store.save(a_day(date(2026, 12, 22), RELIANCE))
        assert await store.save(a_day(date(2026, 12, 23)))
        assert not await store.save(a_day(date(2026, 12, 22)))

        newest = (await client.get("/api/v1/leads")).json()
        assert (newest["day"], newest["leads"]) == ("2026-12-23", [])
        last = client.services.provider.last_session()
        assert newest["unlisted_day"] == (str(last) if last > date(2026, 12, 23) else None)
        older = (await client.get("/api/v1/leads", params={"day": "2026-12-22"})).json()
        assert older["leads"][0]["symbol"] == "RELIANCE"
        assert older["leads"][0]["invalid_below"] == "95"
        record = (await client.get("/api/v1/leads/record")).json()
        assert [row["symbol"] for row in record["rows"]] == ["RELIANCE"]

        assert await store.first_broken() is None
        sessions = client.services.sessions
        with pytest.raises(DBAPIError):
            async with sessions.begin() as session:
                await session.execute(update(LeadDayRow).values(payload="{}"))
        async with sessions.begin() as session:  # someone with the database file
            await session.execute(text("DROP TRIGGER lead_days_no_update"))
            first = update(LeadDayRow).where(LeadDayRow.seq == 1)
            await session.execute(first.values(payload="{}"))
        assert await store.first_broken() == 1
