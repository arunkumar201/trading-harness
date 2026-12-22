import time
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from harness_market import Flag, InstrumentId, InstrumentMaster, InstrumentVersion, TickGate
from harness_market.quality import Rejected
from harness_market.reference import Delisted, NotYetListed, Renamed, UnknownInstrument
from market_support import INFY, tick

# Made-up companies.
OLD = InstrumentVersion(
    instrument_uid="U1",
    exchange="NSE",
    symbol="OLDCO",
    isin="INE000A01001",
    name="Old Co",
    series="EQ",
    sector="IT",
    tick_size=Decimal("0.05"),
    lot_size=1,
    circuit_band_pct=Decimal(20),
    valid_from=date(2024, 1, 1),
    valid_to=date(2025, 5, 31),
    source="test",
)
NEW = replace(OLD, symbol="NEWCO", name="New Co", valid_from=date(2025, 6, 1), valid_to=None)


def test_a_symbol_change_keeps_the_same_stock() -> None:
    master = InstrumentMaster([NEW, OLD])
    before = master.resolve("NSE", "oldco", date(2025, 5, 31))
    after = master.resolve("NSE", "NEWCO", date(2025, 6, 1))
    assert before.instrument_uid == after.instrument_uid == "U1"
    with pytest.raises(Renamed) as renamed:
        master.resolve("NSE", "OLDCO", date(2025, 6, 1))
    assert renamed.value.new_symbol == "NEWCO"
    with pytest.raises(NotYetListed):
        master.resolve("NSE", "NEWCO", date(2025, 1, 1))
    with pytest.raises(UnknownInstrument):
        master.resolve("BSE", "NEWCO", date(2025, 7, 1))
    assert master.by_isin("INE000A01001", date(2025, 7, 1)) == [NEW]


def test_delisting_and_overlaps() -> None:
    master = InstrumentMaster([OLD])
    with pytest.raises(Delisted):
        master.resolve("NSE", "OLDCO", date(2025, 6, 1))
    clash = replace(NEW, valid_from=date(2025, 5, 1))
    with pytest.raises(ValueError, match=r"OLDCO.*NEWCO|NEWCO.*OLDCO"):
        InstrumentMaster([OLD, clash])


def test_a_new_exchange_list_closes_and_opens_records(tmp_path: Path) -> None:
    master = InstrumentMaster([NEW, replace(NEW, instrument_uid="U2", symbol="GONE", isin="X2")])
    on = date(2026, 1, 5)
    listing = [
        replace(NEW, circuit_band_pct=Decimal(10)),
        replace(NEW, instrument_uid="U3", symbol="FRESH", isin="X3"),
    ]
    after = master.apply_listing("NSE", listing, on)
    assert after.resolve("NSE", "NEWCO", date(2026, 1, 4)).circuit_band_pct == 20
    assert after.resolve("NSE", "NEWCO", on).circuit_band_pct == 10
    assert after.resolve("NSE", "FRESH", on).valid_from == on
    with pytest.raises(Delisted):
        after.resolve("NSE", "GONE", on)
    # The same list again changes nothing.
    assert after.apply_listing("NSE", listing, date(2026, 2, 1)).versions == after.versions
    after.to_csv(tmp_path / "master.csv")
    assert InstrumentMaster.from_csv(tmp_path / "master.csv").versions == after.versions


def test_a_face_value_change_gives_a_new_isin_but_the_same_stock() -> None:
    master = InstrumentMaster([NEW])
    after = master.apply_listing("NSE", [replace(NEW, isin="X9")], date(2026, 1, 5))
    assert after.resolve("NSE", "NEWCO", date(2026, 1, 5)).instrument_uid == "U1"
    assert len(after.versions) == 2


def test_the_gate_uses_the_days_tick_size_band_and_auction_list() -> None:
    record = replace(
        NEW,
        symbol="INFY",
        closing_auction=True,
        circuit_band_pct=Decimal(5),
        valid_from=date(2026, 1, 1),
    )
    gate = TickGate(instruments=InstrumentMaster([record]))
    gate.prev_close[INFY] = Decimal(100)
    off = gate.check(tick("10:00:00", 100.02))
    far = gate.check(tick("10:00:01", 106))
    auction = gate.check(tick("15:20:00", 101))
    assert not isinstance(off, Rejected) and off.flags == {Flag.OFF_TICK}
    assert not isinstance(far, Rejected) and far.flags == {Flag.PRICE_JUMP}
    assert not isinstance(auction, Rejected) and Flag.AUCTION in auction.flags


def test_lookups_are_fast_enough_for_risk_checks() -> None:
    versions = [
        replace(NEW, instrument_uid=f"U{n}", symbol=f"S{n}", isin=f"I{n}") for n in range(2000)
    ]
    master = InstrumentMaster(versions)
    who, day = InstrumentId("NSE:S1500"), date(2026, 1, 5)
    start = time.perf_counter()
    for _ in range(100_000):
        master.find(who, day)
    each = (time.perf_counter() - start) / 100_000
    print(f"\nlookup: {each * 1e6:.2f} microseconds")
    assert each < 10e-6
