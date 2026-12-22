"""One name for an instrument across every provider: ``NSE:RELIANCE``, ``BSE:500325``."""

from __future__ import annotations

import re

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
    def of(cls, symbol: str, exchange: str = "NSE") -> InstrumentId:
        return cls(f"{exchange}:{symbol}")

    @property
    def exchange(self) -> str:
        return self.partition(":")[0]

    @property
    def symbol(self) -> str:
        return self.partition(":")[2]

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
