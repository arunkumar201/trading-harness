"""One name for an instrument across every provider: ``NSE:RELIANCE``, ``BSE:500325``."""

from __future__ import annotations

import re
from typing import Any

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema

EXCHANGES = ("NSE", "BSE")
_PATTERN = re.compile(r"(NSE|BSE):[A-Z0-9&_-]{1,32}")
_SUFFIX = {"NSE": ".NS", "BSE": ".BO"}


class InstrumentId(str):
    """A ``str``, so it works as a dict key, in JSON and wherever other packages want text."""

    __slots__ = ()

    def __new__(cls, text: str) -> InstrumentId:
        if isinstance(text, InstrumentId):
            return text
        value = text.strip().upper()
        if not _PATTERN.fullmatch(value):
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
    """The same for both listings of a company: ``RELIANCE`` for ``BSE:RELIANCE`` too."""
    return symbol.rpartition(":")[2]


__all__ = ["EXCHANGES", "InstrumentId", "company_of"]
