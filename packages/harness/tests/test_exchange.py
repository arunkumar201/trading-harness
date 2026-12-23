"""How the exchange's rules for a stock join the account's own limits."""

from decimal import Decimal

import pytest
from harness.exchange import with_rule
from harness.risk import InstrumentRule, RiskLimits


@pytest.mark.parametrize(
    ("own", "exchange", "band"),
    [(20, 5, "0.05"), (5, 20, "0.05"), (20, None, "0.2")],
)
def test_the_narrower_band_counts(own: float, exchange: float | None, band: str) -> None:
    limits = RiskLimits(circuit_band_pct=own)
    joined = with_rule(limits, "A", InstrumentRule(circuit_band_pct=exchange))
    assert joined.band("A") == Decimal(band)
    assert joined.band("B") == limits.band("B")


def test_the_exchange_s_list_never_loosens_a_rule_that_a_person_set() -> None:
    own = InstrumentRule(tradable=False, lot_size=10, circuit_band_pct=2)
    limits = RiskLimits(instrument_rules={"A": own})
    joined = with_rule(limits, "A", InstrumentRule(tick_size=0.01, circuit_band_pct=20)).rule("A")
    assert (joined.tradable, joined.lot_size, joined.circuit_band_pct) == (False, 10, 2)
    assert joined.tick_size == Decimal("0.01")
    assert limits.rule("A") == own
