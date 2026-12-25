"""Reads a source's rows, checks every one, and answers what was known at a moment."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Protocol

from pydantic import Field, TypeAdapter, ValidationError

from harness_market.company_accounts.records import Statement
from harness_market.ids import InstrumentId


class AccountsSource(Protocol):
    """Where accounts come from."""

    @property
    def name(self) -> str: ...

    @property
    def synthetic(self) -> bool:
        """Whether the figures are made up. Every record read from here says the same."""
        ...

    def rows(self, instrument: InstrumentId, /) -> Iterable[Mapping[str, object]]:
        """Every version of every statement, named as in ``records``, ``statement`` included.

        Leave out ``source`` and ``synthetic``. Nothing for a company it doesn't know.
        """
        ...


@dataclass(frozen=True, slots=True)
class CompanyAccounts:
    statements: tuple[Statement, ...]
    """Every version that could be used, whenever it became public. Show ``known`` instead."""
    rejected: tuple[str, ...]
    """The rows that were left out, and why."""

    @property
    def mismatches(self) -> list[str]:
        """The totals that do not add up. Their statements are kept as published."""
        return [
            f"{s.instrument} {s.basis} {s.statement}, {s.period} to {s.period_end}: {text}"
            for s in self.statements
            for text in s.mismatches()
        ]

    def known(self, at: datetime) -> list[Statement]:
        """What was public at ``at``, oldest period first, each as its newest version said then."""
        if at.utcoffset() is None:
            raise ValueError("at needs a time zone.")
        newest: dict[object, Statement] = {}
        for statement in sorted(self.statements, key=lambda s: s.available_at):
            if statement.available_at <= at:
                newest[_key(statement)] = statement
        return sorted(newest.values(), key=lambda s: (s.period_end, s.period, s.statement, s.basis))


_ROW: TypeAdapter[Statement] = TypeAdapter(Annotated[Statement, Field(discriminator="statement")])


def read_accounts(source: AccountsSource, instrument: InstrumentId) -> CompanyAccounts:
    """One company's accounts. A row that can't be used is left out and named in ``rejected``."""
    rejected: list[str] = []
    # By statement and moment. Two different ones together leave no way to tell which is right.
    versions: dict[object, set[Statement]] = {}
    for number, row in enumerate(source.rows(instrument), 1):
        try:
            statement = _ROW.validate_python(
                {**row, "source": source.name, "synthetic": source.synthetic}
            )
        except ValidationError as error:
            rejected.append(f"Row {number}: {_reasons(error)}")
            continue
        if statement.instrument != instrument:
            rejected.append(f"Row {number}: it is about another company, {statement.instrument}.")
            continue
        versions.setdefault((_key(statement), statement.available_at), set()).add(statement)
    for same in versions.values():
        if len(same) > 1:
            one = next(iter(same))
            rejected.append(
                f"{len(same)} different versions of the {one.basis} {one.statement}, {one.period} "
                f"to {one.period_end}, became public at the same moment."
            )
    return CompanyAccounts(
        tuple(statement for same in versions.values() if len(same) == 1 for statement in same),
        tuple(rejected),
    )


def _key(statement: Statement) -> object:
    return statement.statement, statement.period, statement.period_end, statement.basis


def _reasons(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, e['loc'])) or 'row'}: {e['msg']}"
        for e in error.errors(include_url=False, include_input=False)
    )
