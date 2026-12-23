"""Events to stocks, tested through the public interface."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from harness.market import Instrument
from harness_research.mapping import EventImpact, load_exposures, map_events

# Forty headlines and what each should link to, written before the matcher. An entry is
# (title, country, {symbol: direction}); a match counts only when both are right.
_STOCKS = """
IOC:Energy BPCL:Energy HINDPETRO:Energy ONGC:Energy RELIANCE:Energy ASIANPAINT: BERGEPAINT:
INDIGO: MRF: APOLLOTYRE: ULTRACEMCO:Infra TCS:IT INFY:IT SUNPHARMA:Pharma HINDUNILVR:FMCG
HEROMOTOCO:Auto BAJAJ-AUTO:Auto M&M:Auto MARUTI:Auto ESCORTS: CHAMBLFERT: RCF: NTPC:Energy
NHPC:Energy TATASTEEL:Metals JSWSTEEL:Metals SAIL:Metals LT:Infra TITAN: KALYANKJIL: SENCO:
MUTHOOTFIN: MANAPPURAM: HDFCBANK:Banks
"""
_NAMES = {"TITAN": "Titan Company", "INFY": "Infosys", "MARUTI": "Maruti Suzuki", "SAIL": ""}
STOCKS = [
    Instrument(symbol=symbol, name=_NAMES.get(symbol, ""), sector=sector)
    for symbol, sector in (entry.split(":") for entry in _STOCKS.split())
]


def _all(direction: int, symbols: str) -> dict[str, int]:
    return dict.fromkeys(symbols.split(), direction)


_OMC = "IOC BPCL HINDPETRO"
_OIL_USERS = "ASIANPAINT BERGEPAINT INDIGO MRF APOLLOTYRE ULTRACEMCO HINDUNILVR"
CRUDE_UP = {**_all(-1, f"{_OMC} {_OIL_USERS}"), "ONGC": 1, "RELIANCE": 0}
CRUDE_DOWN = {**_all(1, f"{_OMC} {_OIL_USERS}"), "ONGC": -1, "RELIANCE": 0}
_RUPEE = f"TCS INFY SUNPHARMA | {_OMC} INDIGO ASIANPAINT BERGEPAINT HINDUNILVR"
_EARNERS, _IMPORTERS = _RUPEE.split(" | ")
RUPEE_WEAK = {**_all(1, _EARNERS), **_all(-1, _IMPORTERS)}
RUPEE_STRONG = {**_all(-1, _EARNERS), **_all(1, _IMPORTERS)}
_EVERY = " ".join(stock.symbol for stock in STOCKS)
US_RATES_UP = {**_all(-1, _EVERY)}
US_RATES_DOWN = {**_all(1, _EVERY)}
_RAIN = "HINDUNILVR HEROMOTOCO BAJAJ-AUTO M&M ESCORTS CHAMBLFERT RCF NHPC"
MONSOON_GOOD = {**_all(1, _RAIN), "NTPC": -1}
MONSOON_BAD = {**_all(-1, _RAIN), "NTPC": 1}
_STEEL_MAKERS = "TATASTEEL JSWSTEEL SAIL"
_STEEL_USERS = "HEROMOTOCO BAJAJ-AUTO M&M MARUTI ULTRACEMCO LT"
STEEL_UP = {**_all(1, _STEEL_MAKERS), **_all(-1, _STEEL_USERS)}
STEEL_DOWN = {**_all(-1, _STEEL_MAKERS), **_all(1, _STEEL_USERS)}
_LENDERS = "MUTHOOTFIN MANAPPURAM"
_JEWELLERS = "TITAN KALYANKJIL SENCO"
GOLD_UP = {**_all(1, _LENDERS), **_all(-1, _JEWELLERS)}
GOLD_DOWN = {**_all(-1, _LENDERS), **_all(1, _JEWELLERS)}

EXAMPLES: list[tuple[str, str | None, dict[str, int]]] = [
    # crude oil
    ("Oil jumps 5% as supply fears grow", None, CRUDE_UP),
    ("Crude oil prices surge past $90", None, CRUDE_UP),
    ("Brent falls below $70 on demand worries", None, CRUDE_DOWN),
    ("Sharp drop in crude prices cheers markets in Asia", None, CRUDE_DOWN),
    ("OPEC meets on Sunday to discuss crude oil prices", None, dict.fromkeys(CRUDE_UP, 0)),
    # rupee
    ("Rupee hits record low against the dollar", "IN", RUPEE_WEAK),
    ("Rupee slides 40 paise in early trade", "IN", RUPEE_WEAK),
    ("Rupee strengthens to a two-month high", "IN", RUPEE_STRONG),
    # US rates
    ("Fed raises interest rates by 25 basis points", "US", US_RATES_UP),
    ("US Federal Reserve cuts rates for the first time this year", "US", US_RATES_DOWN),
    ("Markets brace for a Fed rate hike next week", "US", US_RATES_UP),
    # monsoon
    ("IMD forecasts above-normal monsoon this year", "IN", MONSOON_GOOD),
    ("Monsoon rains 20% below normal so far", "IN", MONSOON_BAD),
    ("Deficient monsoon worries farmers", "IN", MONSOON_BAD),
    # steel
    ("Steel prices rise for a third month", "IN", STEEL_UP),
    ("Steel prices ease as imports grow", "IN", STEEL_DOWN),
    # gold
    ("Gold prices surge to a record high", None, GOLD_UP),
    ("Gold slips as dollar firms", None, GOLD_DOWN),
    # named companies
    ("Infosys wins a large European contract", "IN", {"INFY": 0}),
    ("Titan Company reports festive season numbers", "IN", {"TITAN": 0}),
    ("SAIL appoints a new chairman", "IN", {"SAIL": 0}),
    ("M&M unveils a new tractor range", "IN", {"M&M": 0}),
    ("Maruti Suzuki to add a third shift", "IN", {"MARUTI": 0}),
    # nothing to link
    ("Titan submersible hearing resumes", "US", {}),
    ("Ships set sail from Kochi for a naval drill", "IN", {}),
    ("India wins gold at the Asian Games", "IN", {}),
    ("Parliament's Monsoon Session begins on Monday", "IN", {}),
    ("Palm oil prices rise in Malaysia", "MY", {}),
    ("Doctors say olive oil cuts heart risk", None, {}),
    ("Crude bombs recovered ahead of local polls", "IN", {}),
    ("Fed up residents protest over potholes", "IN", {}),
    ("Pakistani rupee falls against the dollar", "PK", {}),
    ("A man of steel rises to lead the club", None, {}),
    ("Fed chair to visit a local school", "US", {}),
    ("Coastal storm warning issued in the Pacific", None, {}),
    ("Government approves a new national sports policy", "IN", {}),
    ("Heavy monsoon floods hit Bangladesh", "BD", {}),
    ("Golden jubilee celebrations for the city museum", "IN", {}),
    ("Film crew strikes oil-rich drama with viewers", "IN", {}),
    ("Election commission announces poll dates", "IN", {}),
]


@dataclass
class Headline:
    id: str
    title: str
    country: str | None = None


def impacts(title: str, country: str | None = None) -> dict[str, EventImpact]:
    return {i.instrument_id: i for i in map_events([Headline("e1", title, country)], STOCKS)}


def test_example_set_has_no_wrong_match_and_finds_most_expected() -> None:
    expected: set[tuple[str, str, int]] = set()
    found: set[tuple[str, str, int]] = set()
    for title, country, links in EXAMPLES:
        expected |= {(title, symbol, direction) for symbol, direction in links.items()}
        found |= {(title, s, i.direction) for s, i in impacts(title, country).items()}
    assert found - expected == set()
    assert len(found & expected) >= 0.8 * len(expected), f"{len(found)} of {len(expected)}"


def test_a_third_of_the_examples_link_to_nothing() -> None:
    assert len(EXAMPLES) == 40
    assert sum(not links for _, _, links in EXAMPLES) >= 14


def test_impact_names_its_rule_path_and_evidence() -> None:
    paint = impacts("Oil jumps 5%")["ASIANPAINT"]
    assert paint.path[0] == "crude oil up"
    assert paint.path[-1] == "ASIANPAINT"
    assert paint.evidence == ["e1", paint.rule_id]
    named = impacts("Infosys wins a contract")["INFY"]
    assert (named.rule_id, named.evidence, named.direction) == ("named-in-title", ["e1"], 0)
    assert named.path


def test_a_stock_row_wins_over_its_sector_and_the_market() -> None:
    assert impacts("Fed rate hike expected")["TCS"].rule_id == "us-rates-it"
    assert impacts("Fed rate hike expected")["IOC"].rule_id == "us-rates-market"


def test_two_factors_give_two_impacts() -> None:
    found = map_events([Headline("e1", "Crude surges as rupee slides")], STOCKS)
    assert len({i.rule_id for i in found if i.instrument_id == "IOC"}) == 2


@pytest.mark.parametrize(
    "title",
    [
        "Oil fails to rise despite cuts",
        "Will crude oil prices rise?",
        "Crude oil rises even as Brent falls",
        "Normal monsoon unlikely",
        "Gold prices may not rise",
    ],
)
def test_an_unclear_move_has_no_direction(title: str) -> None:
    assert {i.direction for i in impacts(title).values()} <= {0}


@pytest.mark.parametrize(
    ("title", "rule", "direction"),
    [
        ("A weaker rupee lifts exporters", "usdinr-it", 1),
        ("Fed signals rate hike risk", "us-rates-it", -1),
        ("Rising crude prices squeeze margins", "crude-indigo", -1),
        ("Gold hits a new record high", "gold-muthoot", 1),
    ],
)
def test_other_ways_of_saying_a_move(title: str, rule: str, direction: int) -> None:
    found = {i.rule_id: i.direction for i in map_events([Headline("e1", title)], STOCKS)}
    assert found[rule] == direction


def test_no_stocks_and_no_events() -> None:
    assert map_events([], STOCKS) == []
    assert map_events([Headline("e1", "Oil jumps 5%")], []) == []


ROW = """
- id: x
  factor: gold
  stock: TITAN
  direction: -1
  strength: low
  reason: demand
  source: https://example.com/a
  checked_on: 2026-12-23
"""


def test_a_good_row_loads() -> None:
    assert load_exposures(ROW)[0].stock == "TITAN"


@pytest.mark.parametrize(
    "text",
    [
        ROW.replace("  source: https://example.com/a\n", ""),
        ROW.replace("https://example.com/a", '""'),
        ROW.replace("https://example.com/a", "a friend"),
        ROW.replace("  stock: TITAN\n", ""),
        ROW.replace("  stock: TITAN\n", "  stock: TITAN\n  sector: auto\n"),
        ROW + ROW,
    ],
)
def test_a_bad_row_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        load_exposures(text)


def test_the_shipped_table_loads() -> None:
    assert len(load_exposures()) >= 30
