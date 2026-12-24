"""The accounts of a company through the API and the chat."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import orjson
import pytest
from api_support import Client, Connect, ScriptedModel, Step
from harness.tools import ToolResult
from harness_api.chat.amounts import invented_amounts
from harness_api.company_accounts import CompanyAccountsConnector, CompanyAccountsInput
from harness_market.company_accounts import Basis, Period, Unit

PATH = "/api/v1/market/company-accounts/"
NOW = datetime(2026, 12, 24, 6, tzinfo=UTC)


def row(statement: str, end: date, published: datetime, **figures: Any) -> dict[str, object]:
    return {
        "statement": statement,
        "instrument": "NSE:ACME",
        "period": Period.QUARTER,
        "period_end": end,
        "basis": Basis.CONSOLIDATED,
        "currency": "INR",
        "unit": Unit.CRORE,
        "available_at": published,
        **figures,
    }


class Source:
    name = "Test accounts"
    synthetic = False

    def __init__(self, *rows: dict[str, object]) -> None:
        self._rows = rows

    def rows(self, _: object, /) -> list[Mapping[str, object]]:
        return list(self._rows)


async def answer(
    *rows: dict[str, object], limit: int = 4, known_at: datetime | None = None
) -> ToolResult:
    connector = CompanyAccountsConnector(lambda: NOW, lambda _: Source(*rows))
    (tool,) = connector.tools()
    return await tool.handler(CompanyAccountsInput(symbol="acme", limit=limit, known_at=known_at))


SEPTEMBER, JUNE = date(2026, 9, 30), date(2026, 6, 30)
FIRST = datetime(2026, 11, 4, 12, tzinfo=UTC)


async def test_the_accounts_of_a_company(client: Client) -> None:
    body = (await client.get(PATH + "zelqora?limit=8")).json()
    assert (body["symbol"], body["currency"], body["unit"]) == ("ZELQORA", "INR", "crore")
    assert body["meta"]["synthetic"] is True
    ends = [q["period_end"] for q in body["quarters"]]
    assert len(ends) == 8 and ends == sorted(ends, reverse=True)
    assert all(y["period_end"].endswith("-03-31") for y in body["years"])
    for period in body["quarters"] + body["years"]:
        assert period["results"]["first_published_at"][:10] > period["period_end"]
        assert period["balance"]["published_at"][:10] > period["period_end"]
    # The same company, looked at on the other exchange.
    assert (await client.get(PATH + "BSE:ZELQORA?limit=8")).json() == body


async def test_unknown_companies_and_wrong_questions(client: Client) -> None:
    none = (await client.get(PATH + "NOSUCH")).json()
    assert (none["quarters"], none["years"], none["currency"]) == ([], [], None)
    assert (await client.get(PATH + "not%20one")).status_code == 404
    assert (await client.get(PATH + "ZELQORA?limit=21")).status_code == 422


async def test_debt_that_is_not_known_is_never_zero(client: Client) -> None:
    body = (await client.get(PATH + "NIMBRASK")).json()
    assert {q["balance"]["debt"] for q in body["quarters"]} == {None}
    assert {q["balance"]["debt_to_equity"] for q in body["quarters"]} == {None}
    assert body["quarters"][0]["balance"]["cash"] is not None
    said = await client.ask("How much debt does NIMBRASK have?")
    text = "".join(data["text"] for kind, data in said if kind == "token")
    assert "debt was not known" in text and "synthetic demo data" in text


async def test_a_corrected_figure_keeps_the_day_it_first_became_public() -> None:
    later = FIRST + timedelta(days=30)
    result = await answer(
        row("profit_and_loss", SEPTEMBER, FIRST, revenue="110"),
        row("profit_and_loss", SEPTEMBER, later, revenue="100"),
        row("profit_and_loss", SEPTEMBER, NOW + timedelta(days=1), revenue="90"),
    )
    (quarter,) = result.data["quarters"]
    assert quarter["results"]["sales"] == "100" and quarter["results"]["net_profit"] is None
    assert quarter["results"]["first_published_at"] == "2026-11-04T12:00:00Z"
    assert quarter["results"]["published_at"] == "2026-12-04T12:00:00Z"
    assert quarter["balance"] is None
    assert "public since 2026-11-04. Corrected on 2026-12-04." in result.summary
    assert "made-up" not in result.summary and result.synthetic is False


async def test_the_accounts_as_they_were_known_on_an_earlier_day() -> None:
    later = FIRST + timedelta(days=30)
    rows = (
        row("profit_and_loss", JUNE, FIRST - timedelta(days=90), revenue="80"),
        row("profit_and_loss", SEPTEMBER, FIRST, revenue="110"),
        row("profit_and_loss", SEPTEMBER, later, revenue="100"),
        row("profit_and_loss", SEPTEMBER, NOW + timedelta(days=1), revenue="90"),
    )

    async def newest(known_at: datetime) -> tuple[str, str]:
        quarter = (await answer(*rows, known_at=known_at)).data["quarters"][0]
        return quarter["period_end"], quarter["results"]["sales"]

    assert await newest(FIRST - timedelta(days=1)) == ("2026-06-30", "80")
    assert await newest(FIRST) == ("2026-09-30", "110")
    assert await newest(later) == ("2026-09-30", "100")
    assert await newest(NOW + timedelta(days=9)) == ("2026-09-30", "100")  # never the future


async def test_periods_printed_in_other_units_and_currencies() -> None:
    result = await answer(
        row("profit_and_loss", JUNE, FIRST, unit=Unit.LAKH, revenue="12345"),
        row("profit_and_loss", date(2026, 3, 31), FIRST, currency="USD", revenue="5"),
        row("profit_and_loss", SEPTEMBER, FIRST, revenue="200"),
        row("balance_sheet", SEPTEMBER, FIRST, total_assets="9", total_liabilities="1", equity="1"),
    )
    assert result.data["unit"] == "crore"
    sales = [Decimal(q["results"]["sales"]) for q in result.data["quarters"]]
    assert sales == [Decimal(200), Decimal("123.45")]
    assert result.data["meta"]["issues"] == [
        "The figures to 2026-09-30 do not add up as they were published.",
        "Periods in another currency are left out.",
    ]


async def test_the_usual_answer_fits_what_a_model_reads(client: Client) -> None:
    body = {"arguments": {"symbol": "ZELQORA"}}
    reply = (await client.post("/api/v1/tools/get_company_accounts", json=body)).json()
    assert len(orjson.dumps(reply["data"])) <= client.services.settings.chat_tool_result_chars


def _held() -> list[ToolResult]:
    data = {"unit": "crore", "quarters": [{"results": {"sales": "1234.56", "net_profit": "-80.5"}}]}
    return [ToolResult(summary="", data=data, source="Test")]


@pytest.mark.parametrize(
    "text",
    [
        "Sales were ₹1,234.56 crore, with a loss of 80.5 Cr.",
        "Sales were about 1,235 crore.",
        "Sales were 12.3 billion.",
        "Is it true that profit was 7 crore? No.",
        "The stock traded 9 lakh shares.",
    ],
)
def test_amounts_that_a_tool_or_the_person_gave_stand(text: str) -> None:
    assert invented_amounts(text, ["Was profit 7 crore?"], _held()) == []


def test_an_amount_that_no_tool_gave_is_named() -> None:
    text = "Sales were 1,234.56 crore. Debt is ₹500 crore, and cash 20 lakh."
    assert invented_amounts(text, [], _held()) == [
        "Correction: no tool here gave 500 crore and 20 lakh. Please ignore that figure."
    ]


async def test_the_chat_takes_back_an_amount_of_its_own(connect: Connect) -> None:
    call = Step("", ("get_company_accounts", {"symbol": "ZELQORA"}))
    model = ScriptedModel(steps=[call, Step("Sales were 987654 crore.")])
    async with connect(model=model) as client:
        said = await client.ask("How are the sales of ZELQORA?")
    text = "".join(data["text"] for kind, data in said if kind == "token")
    assert "Correction: no tool here gave 987654 crore." in text
    assert "synthetic demo data" in text
