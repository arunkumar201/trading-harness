"""News for the researchers: where it comes from, and which stocks each item is about.

Titles come from the open web, so they are data. Matching only looks for words in them; it uses
no model, and the same input always gives the same matches.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, Protocol

from harness.calendar import IST
from harness.market import Instrument
from harness.tools import ToolError, ToolResult
from pydantic import BaseModel, Field, ValidationError

from harness_research.india import NSE_LARGE_CAPS


class NewsItem(BaseModel):
    """One headline. ``title`` and ``source`` are untrusted text."""

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    category: str = "news"
    country: str | None = None
    source: str
    url: str | None = None
    occurred_at: str | None = None
    severity: str = "unknown"


class NewsFeed(BaseModel):
    """Headlines and where they came from. ``note`` is a plain sentence when something is off."""

    items: list[NewsItem]
    as_of: str | None
    provider: str
    synthetic: bool = False
    note: str | None = None


class NewsSource(Protocol):
    async def latest(self) -> NewsFeed:
        """The newest headlines. Raises ``ToolError`` with a plain message when unavailable."""
        ...


# Title, category, country, severity, hours before the start of today. Newest first.
_SAMPLES: tuple[tuple[str, str, str | None, str, int], ...] = (
    ("Zelqora Systems wins a five-year cloud contract", "news", "IN", "low", 8),
    ("RBI keeps the repo rate unchanged", "economic", "IN", "medium", 12),
    ("Vaultora Bank reports slower deposit growth", "news", "IN", "medium", 18),
    ("Crude rises as OPEC delays an output increase", "economic", None, "medium", 32),
    ("USFDA clears two Indian plants after inspection", "news", "IN", "low", 36),
    ("Sensex and Nifty end flat in thin trade", "economic", "IN", "low", 38),
    ("Auto sales rise on festive demand", "economic", "IN", "low", 57),
    ("Indian IT services firms expect higher US spending", "news", "IN", "low", 62),
    ("FMCG makers see rural demand improving", "economic", "IN", "low", 81),
    ("Steel prices ease as imports grow", "economic", "IN", "medium", 86),
    ("Government approves new highway projects", "news", "IN", "low", 105),
    ("Coastal storm warning issued in the Pacific", "disaster", None, "medium", 110),
)


class SampleNews:
    """Invented headlines about the demo companies, dated just before ``today``."""

    def __init__(self, today: date | None = None) -> None:
        self._today = today

    async def latest(self) -> NewsFeed:
        midnight = datetime.combine(self._today or datetime.now(IST).date(), time(), IST)
        return NewsFeed(
            items=[
                NewsItem(
                    id=f"sample-{number:02d}",
                    title=title,
                    category=category,
                    country=country,
                    source="Sample wire",
                    occurred_at=(midnight - timedelta(hours=hours)).isoformat(),
                    severity=severity,
                )
                for number, (title, category, country, severity, hours) in enumerate(_SAMPLES, 1)
            ],
            as_of=midnight.isoformat(),
            provider="Sample news (made up)",
            synthetic=True,
        )


class NoNews:
    """In place of ``SampleNews`` beside real prices, where a made-up headline could be believed."""

    async def latest(self) -> NewsFeed:
        return NewsFeed(
            items=[],
            as_of=None,
            provider="No news service",
            note="World news is not loaded. Made-up headlines are never shown beside real prices.",
        )


class ToolNews:
    """Headlines from the ``get_world_events`` tool, whichever service provides it."""

    def __init__(self, run_tool: Callable[[str, dict[str, Any]], Awaitable[ToolResult]]) -> None:
        self._run_tool = run_tool

    async def latest(self) -> NewsFeed:
        # India is asked for by itself: in one list, world events would push its news off the end.
        indian = await self._run_tool("get_world_events", {"country": "IN", "limit": 50})
        result = await self._run_tool("get_world_events", {"limit": 50})
        rows: list[Any] = []
        for reply in (indian, result):
            found = reply.data.get("events")
            if not isinstance(found, list):
                raise ToolError(f"{reply.source} sent news in a form this app can't read.")
            rows += found
        items: list[NewsItem] = []
        read: set[str] = set()
        unread: set[str] = set()
        for row in rows:
            try:
                item = NewsItem.model_validate(row)
            except ValidationError:
                unread.add(repr(row))  # one bad row may come in both replies
                continue
            if item.id not in read:
                read.add(item.id)
                items.append(item)
        notes = []
        if result.data.get("health") != "ok":
            notes.append(
                f"{result.source} is only partly working, so news may be missing or out of date."
            )
        if skipped := len(unread):
            notes.append(f"News items left out because they could not be read: {skipped}.")
        return NewsFeed(
            items=items,
            as_of=result.as_of,
            provider=result.source,
            synthetic=result.synthetic,
            note=" ".join(notes) or None,
        )


class SwitchedNews:
    """The real news while it is on, and the sample while it is off. Asked at every reading."""

    def __init__(self, is_live: Callable[[], bool], live: NewsSource, sample: NewsSource) -> None:
        self._is_live, self._live, self._sample = is_live, live, sample

    async def latest(self) -> NewsFeed:
        return await (self._live if self._is_live() else self._sample).latest()


class Match(BaseModel):
    """An item that bears on a stock, how closely, and the words that say so."""

    item_id: str
    symbol: str
    level: Literal["company", "sector", "market"]
    reason: str


def _words(*patterns: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{'|'.join(patterns)})\b", re.IGNORECASE)


# "IT" alone is never enough: it is an English word, and "IT raids" in India are income tax raids.
_SECTORS = {
    "it": _words(
        r"(?-i:IT) (?:sector|industry|services|stocks|shares|firms?|companies|majors?|exports|"
        r"spending|exporters)",
        r"nifty (?-i:IT)",
        r"software",
        r"outsourcing",
        r"H-?1B",
    ),
    "banks": _words(
        r"RBI",
        r"Reserve Bank of India",
        r"repo rates?",
        r"(?<!west )(?<!left )(?<!blood )(?<!food )(?<!power )(?<!river )banks?(?! on\b)",
        r"banking",
        r"lenders?",
        r"NBFCs?",
    ),
    "energy": _words(
        r"crude(?! (?:palm|bombs?|explosives?|devices?|weapons?|jokes?|remarks?)\b)",
        r"(?<!palm )(?<!edible )(?<!cooking )(?<!olive )oil prices?",
        r"OPEC",
        r"power grids?",
        r"natural gas",
        r"LNG",
        r"coal",
        r"electricity",
        r"(?:solar|wind) power",
        r"renewables?",
    ),
    "pharma": _words(
        r"US ?FDA",
        r"drug approvals?",
        r"drug ?makers?",
        r"generic drugs?",
        r"pharma(?:ceuticals?)?",
        r"vaccines?",
    ),
    "auto": _words(
        r"autos?(?!-| (?:rickshaws?|drivers?)\b)",
        r"(?:auto|car) ?makers?",
        r"automobiles?",
        r"(?:car|vehicle|tractor) sales",
        r"(?:electric|passenger|commercial) vehicles?",
        r"EVs?",
        r"two-wheelers?",
    ),
    "fmcg": _words(
        r"FMCG",
        r"consumer goods",
        r"consumer staples",
        r"packaged foods?",
        r"palm oil",
        r"rural demand",
    ),
    "metals": _words(
        r"metals?", r"steel", r"copper", r"alumini?um", r"zinc", r"iron ore", r"steelmakers?"
    ),
    "infra": _words(
        r"infra(?:structure)?",
        r"highways?",
        r"cement",
        r"expressways?",
        r"(?:road|rail|metro|port) projects?",
    ),
}
# Sectors whose news abroad says little about Indian companies. The others trade on world prices
# and world customers.
_LOCAL_SECTORS = frozenset({"banks", "auto", "fmcg", "infra"})
_MARKET = _words(
    r"(?-i:Nifty|NIFTY)",
    r"Sensex",
    r"SEBI",
    r"Dalal Street",
    r"Indian (?:rupee|economy|markets?|stocks|shares|equities|GDP)",
    r"India(?:['’]s)? (?:economy|stock markets?)",  # noqa: RUF001 (news uses the curly mark)
    r"India\b.*\bGDP",
    r"GDP\b.*\bIndia",
)

# First words of company names that say too little to name one company: descriptions, places,
# business groups with many listed members, and everyday English.
_GENERIC = frozenset(
    """
    adani aditya advanced agro allied american apex apollo asian associated auto bajaj bank banks
    bharat birla blue bombay calcutta capital cement central century chemical chennai city coal
    computer consumer container continental cotton crown dalmia data deccan delhi delta digital
    eastern electric electronics energy engineers essar excel express federal finance financial
    first food foods force future general global godrej gold golden grand great green gujarat hdfc
    heritage hero hindustan home hotel housing icici ideal imperial india indian indo industrial
    infra insurance international kerala kirloskar kotak life madras mahindra
    max media medical metal metals metro modern mumbai national natural network new nippon north
    northern ocean oil orient oriental page paper paramount patel pharma pioneer port power premier
    prime prince punjab quick rail railway rain rajasthan reliance royal rural safari shree shri
    silver sky smart software solar south southern speciality standard star state steel sterling
    sugar summit sundaram super supreme systems tamil tata tech technologies tiger time
    total tourism trade transport tube union united universal urban venus
    victory vision west western wheels wonder world zee
    """.split()  # noqa: SIM905 (a list with one word per line would be 180 lines)
)
# Longer names that contain a company's name but are not that company.
_NOT_A_COMPANY = (
    "Reserve Bank of India",
    "BSE Sensex",
    "BSE Midcap",
    "BSE Smallcap",
    "on BSE",
    "at BSE",
    "SBI Life",
    "SBI Card",
    "SBI Cards",
    "SBI Mutual Fund",
    "HDFC Life",
    "HDFC AMC",
    "ICICI Prudential",
    "ICICI Lombard",
    "US ITC",
    "ITC Hotels",
)
# Symbols that are also everyday words or other bodies' initials. Each needs a stock word.
_WORD_SYMBOLS = frozenset("BSE FACT IDEA INDIA IOC ITC LT NH OIL PAGE TITAN TRENT".split())  # noqa: SIM905
_STOCK_WORDS = ("shares", "stock", "Ltd", "Limited")
_NAME_NOISE = re.compile(r"\(demo\)|\b(?:ltd|limited)\b", re.IGNORECASE)
_TOKEN = re.compile(r"[\w&]+")

_Phrase = tuple[str, ...]


class _Companies:
    """Every phrase that names a company, in one table.

    An exchange lists thousands of stocks, so each title is looked up once rather than searched
    once per stock.
    """

    def __init__(
        self, instruments: Sequence[Instrument], aliases: Mapping[str, Sequence[str]]
    ) -> None:
        # Symbols keep their case, so SAIL the company is not "sail" the word.
        self._symbols: dict[_Phrase, str] = {}
        self._names: defaultdict[_Phrase, set[str]] = defaultdict(set)
        # A one-word name must also be capitalised in the title.
        self._capitalised: defaultdict[_Phrase, set[str]] = defaultdict(set)

        for phrase in _NOT_A_COMPANY:
            self._names[_fold(phrase)] = set()
        for stock in instruments:
            if stock.symbol in _WORD_SYMBOLS:
                for word in _STOCK_WORDS:
                    self._names[_fold(f"{stock.symbol} {word}")].add(stock.symbol)
            else:
                self._symbols[tuple(_TOKEN.findall(stock.symbol))] = stock.symbol
            # A company is named by its whole name or a known alias, never by part of it:
            # "Karnataka" is not Karnataka Bank.
            name = _fold(_NAME_NOISE.sub(" ", stock.name))
            if len(name) > 1:
                self._names[name].add(stock.symbol)
            elif name and len(name[0]) >= 4 and name[0] not in _GENERIC:
                self._capitalised[name].add(stock.symbol)
            for alias in aliases.get(stock.symbol, ()):
                if other := _fold(alias):
                    self._names[other].add(stock.symbol)
        self._longest = max(len(p) for table in (self._symbols, self._names) for p in table)

    def find(self, title: str) -> dict[str, str]:
        """Symbols the title names, with the words that name them."""
        tokens = list(_TOKEN.finditer(title))
        raw = tuple(t.group() for t in tokens)
        folded = tuple(w.casefold() for w in raw)
        found: dict[str, str] = {}
        shouting = title.isupper()  # in capitals a symbol can't be told from a word
        covered = 0  # words before this one belong to a longer name that is already counted
        for start in range(len(raw)):
            for end in range(min(len(raw), start + self._longest), max(start, covered), -1):
                owners = set(self._names.get(folded[start:end], ()))
                known = folded[start:end] in self._names
                if not shouting and (symbol := self._symbols.get(raw[start:end])):
                    owners.add(symbol)
                if raw[start][0].isupper():
                    owners |= self._capitalised.get(folded[start:end], set())
                if owners or known:
                    text = title[tokens[start].start() : tokens[end - 1].end()]
                    for symbol in owners:
                        found.setdefault(symbol, text)
                    covered = end
                    break
        return found


def _fold(text: str) -> _Phrase:
    return tuple(word.casefold() for word in _TOKEN.findall(text))


def match_news(
    items: Sequence[NewsItem],
    instruments: Sequence[Instrument],
    *,
    aliases: Mapping[str, Sequence[str]] | None = None,
) -> list[Match]:
    """Which stocks each item bears on, at most one match per item and stock.

    The closest level wins: the title names the company, then its sector, then the Indian market.
    ``aliases`` maps a symbol to other names for it, on top of those in
    :data:`~harness_research.india.NSE_LARGE_CAPS`. A blank name or sector is fine; that stock
    can then only be matched in the ways that remain.
    """
    stocks = {stock.symbol: stock for stock in instruments}
    known = {symbol: names for symbol, (_, names) in NSE_LARGE_CAPS.items() if symbol in stocks}
    for symbol, names in (aliases or {}).items():
        known[symbol] = (*known.get(symbol, ()), *names)
    companies = _Companies(list(stocks.values()), known)
    out: list[Match] = []
    for item in {item.id: item for item in items}.values():
        named = companies.find(item.title)
        abroad = item.country not in (None, "IN")
        sectors = {
            key: hit.group()
            for key, pattern in _SECTORS.items()
            if not (abroad and key in _LOCAL_SECTORS) and (hit := pattern.search(item.title))
        }
        # Another sector's economic news is not news for the whole market. Rate news is.
        market = _market_reason(item, one_sector=bool(set(sectors) - {"banks"}))
        for symbol, stock in stocks.items():
            sector = stock.sector.strip() or NSE_LARGE_CAPS.get(symbol, ("",))[0]
            level: Literal["company", "sector", "market"]
            if words := named.get(symbol):
                level, reason = "company", f'The title names the company: "{words}".'
            elif words := sectors.get(sector.casefold()):
                level, reason = "sector", f'The title is about the {sector} sector: "{words}".'
            elif market:
                level, reason = "market", market
            else:
                continue
            out.append(Match(item_id=item.id, symbol=symbol, level=level, reason=reason))
    return out


_CLOSENESS = {"company": 0, "sector": 1, "market": 2}


def closest_first(
    matches: Sequence[Match], items: Mapping[str, NewsItem], symbol: str
) -> list[Match]:
    """``symbol``'s matches: company before sector before market, then India, then newest."""
    mine = [m for m in matches if m.symbol == symbol]
    mine.sort(key=lambda m: items[m.item_id].occurred_at or "", reverse=True)
    mine.sort(key=lambda m: (_CLOSENESS[m.level], items[m.item_id].country != "IN"))
    return mine


def _market_reason(item: NewsItem, *, one_sector: bool) -> str | None:
    if hit := _MARKET.search(item.title):
        return f'The title is about the Indian market or economy: "{hit.group()}".'
    if item.country == "IN" and item.category == "economic" and not one_sector:
        return "This is economic news about India."
    return None
