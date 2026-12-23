"""Money, prices and share counts that can't be made from a float."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar, Self

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema


def _validated(kind: type, value: object) -> Any:
    """For models: a wrong type becomes a ``ValueError``, so Pydantic reports it as invalid."""
    if isinstance(value, kind):
        return value
    try:
        return kind(value)
    except TypeError as error:
        raise ValueError(str(error)) from error


class _Amount(Decimal):
    """A ``Decimal`` with a fixed number of places. It is a string in JSON."""

    __slots__ = ()
    places: ClassVar[int]

    def __new__(cls, value: Decimal | int | str) -> Self:
        if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
            raise TypeError(
                f"{cls.__name__} takes a Decimal, int or str, not {type(value).__name__}."
            )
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
        return super().__new__(cls, fixed)

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source: type[Any], handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_plain_validator_function(
            lambda value: _validated(cls, value),
            json_schema_input_schema=core_schema.str_schema(),
            serialization=core_schema.plain_serializer_function_ser_schema(
                str, return_schema=core_schema.str_schema(), when_used="json"
            ),
        )


class Money(_Amount):
    """Rupees in whole paise, of either sign.

    Adding and subtracting give ``Money``. Other arithmetic gives a plain ``Decimal``, which the
    caller rounds with ``harness.money.money`` before wrapping it again.
    """

    __slots__ = ()
    places = 2

    def __add__(self, other: Decimal | int, /) -> Money:
        return Money(super().__add__(other))

    def __radd__(self, other: Decimal | int, /) -> Money:
        return Money(super().__radd__(other))

    def __sub__(self, other: Decimal | int, /) -> Money:
        return Money(super().__sub__(other))

    def __rsub__(self, other: Decimal | int, /) -> Money:
        return Money(super().__rsub__(other))

    def __neg__(self) -> Money:
        return Money(super().__neg__())


class Price(_Amount):
    """Rupees for one share, above zero, to four places."""

    __slots__ = ()
    places = 4

    def __new__(cls, value: Decimal | int | str) -> Self:
        price = super().__new__(cls, value)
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


__all__ = ["Money", "Price", "Quantity"]
