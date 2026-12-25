"""Money, prices and share counts that can't be made from a float.

An amount names its currency, which is rupees when nobody says so. In JSON it is only the number, so
a model that can hold another currency has a ``currency`` field, in front of its amounts.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar, Self

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema

RUPEES = "INR"
"""What an amount is in when nothing says so. Risk limits are always in it."""


class CurrencyMismatch(ValueError):
    """Amounts in two currencies met where only one makes sense, such as in a sum."""


def _validated(kind: type, value: object, *currency: str | None) -> Any:
    """For models: a wrong type becomes a ``ValueError``, so Pydantic reports it as invalid."""
    if isinstance(value, kind) and not any(currency):
        return value
    try:
        return kind(value, *currency)
    except TypeError as error:
        raise ValueError(str(error)) from error


class _Amount(Decimal):
    """A ``Decimal`` with a fixed number of places and a currency. It is a string in JSON.

    Two currencies can't be added, subtracted or put in order, and are never equal. A plain number
    has no currency, so it goes with any.
    """

    __slots__ = ("currency",)
    places: ClassVar[int]
    currency: str
    """ISO 4217 code of three letters."""

    def __new__(cls, value: Decimal | int | str, currency: str | None = None) -> Self:
        if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
            raise TypeError(
                f"{cls.__name__} takes a Decimal, int or str, not {type(value).__name__}."
            )
        if isinstance(value, _Amount):
            if currency not in (None, value.currency):
                raise CurrencyMismatch(f"{value} {value.currency} can't be called {currency}.")
            currency = value.currency
        elif currency is None:
            currency = RUPEES
        elif not (len(currency) == 3 and currency.isascii() and currency.isupper()):
            raise ValueError(f"A currency is three letters such as USD, not {currency!r}.")
        try:
            number = Decimal(value)
            fixed = number.quantize(Decimal(1).scaleb(-cls.places))
        except InvalidOperation:
            raise ValueError(f"Not a {cls.__name__.lower()}: {value!r}.") from None
        # Refused rather than rounded: how to round is the caller's decision.
        if not number.is_finite() or fixed != number:
            raise ValueError(
                f"{cls.__name__} has at most {cls.places} decimal places, not {value!r}."
            )
        amount = super().__new__(cls, fixed)
        amount.currency = currency
        return amount

    def __reduce__(self) -> tuple[Any, ...]:
        return type(self), (str(self), self.currency)  # ``Decimal`` would leave out the currency

    def _same(self, other: object) -> None:
        if isinstance(other, _Amount) and other.currency != self.currency:
            raise CurrencyMismatch(
                f"{self} {self.currency} and {other} {other.currency} are in two currencies."
            )

    def __add__(self, other: Decimal | int, /) -> Decimal:
        self._same(other)
        return super().__add__(other)

    def __radd__(self, other: Decimal | int, /) -> Decimal:
        self._same(other)
        return super().__radd__(other)

    def __sub__(self, other: Decimal | int, /) -> Decimal:
        self._same(other)
        return super().__sub__(other)

    def __rsub__(self, other: Decimal | int, /) -> Decimal:
        self._same(other)
        return super().__rsub__(other)

    def __lt__(self, other: Any, /) -> bool:
        self._same(other)
        return super().__lt__(other)

    def __le__(self, other: Any, /) -> bool:
        self._same(other)
        return super().__le__(other)

    def __gt__(self, other: Any, /) -> bool:
        self._same(other)
        return super().__gt__(other)

    def __ge__(self, other: Any, /) -> bool:
        self._same(other)
        return super().__ge__(other)

    def __eq__(self, other: object, /) -> bool:
        if isinstance(other, _Amount) and other.currency != self.currency:
            return False
        return super().__eq__(other)

    def __ne__(self, other: object, /) -> bool:
        return not self == other

    __hash__ = Decimal.__hash__

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source: type[Any], handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        def read(value: object, info: core_schema.ValidationInfo) -> Any:
            """In the ``currency`` of the model, where it has that field and names it first."""
            return _validated(cls, value, (info.data or {}).get("currency"))

        return core_schema.with_info_plain_validator_function(
            read,
            json_schema_input_schema=core_schema.str_schema(),
            serialization=core_schema.plain_serializer_function_ser_schema(
                str, return_schema=core_schema.str_schema(), when_used="json"
            ),
        )


class Money(_Amount):
    """An amount in whole paise or cents, of either sign.

    Adding and subtracting give ``Money``. Other arithmetic gives a plain ``Decimal``, which the
    caller rounds with ``harness.money.money`` before wrapping it again.
    """

    __slots__ = ()
    places = 2

    def __add__(self, other: Decimal | int, /) -> Money:
        return Money(super().__add__(other), self.currency)

    def __radd__(self, other: Decimal | int, /) -> Money:
        return Money(super().__radd__(other), self.currency)

    def __sub__(self, other: Decimal | int, /) -> Money:
        return Money(super().__sub__(other), self.currency)

    def __rsub__(self, other: Decimal | int, /) -> Money:
        return Money(super().__rsub__(other), self.currency)

    def __neg__(self) -> Money:
        return Money(super().__neg__(), self.currency)


class Price(_Amount):
    """What one share costs, above zero, to four places."""

    __slots__ = ()
    places = 4

    def __new__(cls, value: Decimal | int | str, currency: str | None = None) -> Self:
        price = super().__new__(cls, value, currency)
        if price <= 0:
            raise ValueError(f"A price is above zero, not {value!r}.")
        return price


class Quantity(int):
    """A whole number of shares, zero or more."""

    __slots__ = ()

    def __new__(cls, value: int | str) -> Self:
        if isinstance(value, bool) or not isinstance(value, int | str):
            raise TypeError(f"Quantity takes an int or str, not {type(value).__name__}.")
        number = int(value)
        if number < 0:
            raise ValueError(f"A quantity can't be negative: {value!r}.")
        return super().__new__(cls, number)

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source: type[Any], handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_plain_validator_function(
            lambda value: _validated(cls, value),
            json_schema_input_schema=core_schema.int_schema(ge=0),
            serialization=core_schema.plain_serializer_function_ser_schema(
                int, return_schema=core_schema.int_schema(), when_used="json"
            ),
        )


__all__ = ["RUPEES", "CurrencyMismatch", "Money", "Price", "Quantity"]
