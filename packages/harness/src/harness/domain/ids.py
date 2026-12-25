"""One name for an instrument across every provider: ``NSE:RELIANCE``, ``BSE:500325``.

US names such as ``NYSE:HARBYLUX`` are refused unless ``US_SAMPLE_MARKET=true`` is set in the
environment, so with the market closed no list, search or chart can hold one. What an account holds
stays there when its market closes: :meth:`InstrumentId.held` reads and writes those names.
"""

from __future__ import annotations

import os
import re
from typing import Any

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema

EXCHANGES = ("NSE", "BSE")
"""The exchanges that are always open to the app."""
US_EXCHANGES = ("NYSE", "NASDAQ")
"""Made-up shares only, and closed unless :func:`us_market_open`."""
_PATTERN = re.compile(r"(NSE|BSE|NYSE|NASDAQ):[A-Z0-9&_-]{1,32}")
_SUFFIX = {"NSE": ".NS", "BSE": ".BO"}


def us_market_open() -> bool:
    """True when the setting ``US_SAMPLE_MARKET`` is ``true``. Anything else leaves it closed."""
    return os.environ.get("US_SAMPLE_MARKET", "").strip().lower() == "true"


class InstrumentId(str):
    """A ``str``, so it works as a dict key, in JSON and wherever other packages want text."""

    __slots__ = ()

    def __new__(cls, text: str) -> InstrumentId:
        if isinstance(text, InstrumentId):
            return text
        value = text.strip().upper()
        found = _PATTERN.fullmatch(value)
        if not found or (found[1] in US_EXCHANGES and not us_market_open()):
            raise ValueError(f"An instrument id looks like NSE:RELIANCE, not {text!r}.")
        return super().__new__(cls, value)

    @classmethod
    def parse(cls, text: str) -> InstrumentId:
        """Read the text form. ``str()`` of the result writes it back."""
        return cls(text)

    @classmethod
    def of(cls, symbol: str, exchange: str = "NSE") -> InstrumentId:
        """``symbol`` may carry its exchange already, as :attr:`key` writes a BSE listing."""
        return cls(symbol if ":" in symbol else f"{exchange}:{symbol}")

    @classmethod
    def held(cls, symbol: str) -> InstrumentId:
        """As :meth:`of`, for a share that an account has or had, whether or not its market is open
        now. Never for a name that somebody asks for."""
        value = symbol if ":" in symbol else f"NSE:{symbol}"
        if _PATTERN.fullmatch(value) is None:
            raise ValueError(f"An instrument id looks like NSE:RELIANCE, not {symbol!r}.")
        return super().__new__(cls, value)

    @property
    def exchange(self) -> str:
        return self.partition(":")[0]

    @property
    def symbol(self) -> str:
        return self.partition(":")[2]

    @property
    def key(self) -> str:
        """The symbol that prices and accounts go by: ``RELIANCE`` on NSE, ``BSE:RELIANCE`` on
        BSE, so that the two listings of a company never mix."""
        return self.symbol if self.exchange == "NSE" else str(self)

    def suffixed(self) -> str:
        """The ``RELIANCE.NS`` / ``500325.BO`` form that Yahoo and Vibe-Trading loaders use."""
        if self.exchange not in _SUFFIX:
            raise ValueError(f"{self} has no such form: only NSE and BSE instruments do.")
        return self.symbol + _SUFFIX[self.exchange]

    @classmethod
    def from_suffixed(cls, code: str) -> InstrumentId:
        symbol, _, suffix = code.strip().upper().rpartition(".")
        for exchange, known in _SUFFIX.items():
            if f".{suffix}" == known and symbol:
                return cls.of(symbol, exchange)
        raise ValueError(f"Expected a symbol ending in .NS or .BO, not {code!r}.")

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source: type[Any], handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(
            cls,
            core_schema.str_schema(),
            serialization=core_schema.plain_serializer_function_ser_schema(
                str, return_schema=core_schema.str_schema(), when_used="json"
            ),
        )


def company_of(symbol: str) -> str:
    """The same for both listings of a company: ``RELIANCE`` for ``BSE:RELIANCE`` too.

    A US share keeps its exchange, or it would count as an Indian company with the same letters.
    """
    exchange, _, name = symbol.rpartition(":")
    return symbol if exchange in US_EXCHANGES else name


__all__ = ["EXCHANGES", "US_EXCHANGES", "InstrumentId", "company_of", "us_market_open"]
