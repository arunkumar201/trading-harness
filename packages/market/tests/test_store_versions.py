"""Every published dataset version stays readable, exact and checkable."""

import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from harness_market import BarStore, Flag, InstrumentId, StoredHistory, TimeBar
from harness_market.manifest import DamagedStore, Manifests, UnknownVersion
from harness_market.session import IST, OPEN
from market_support import DAY, INFY, TCS, at

FRIDAY = date(2026, 12, 18)
LAST_YEAR = date(2025, 12, 19)


def bar(
    close: str,
    start: datetime | None = None,
    *,
    interval: str = "1m",
    who: InstrumentId = INFY,
    revision: int = 0,
    flags: frozenset[Flag] = frozenset(),
) -> TimeBar:
    value = Decimal(close)
    start = start or at("10:00:00")
    return TimeBar(who, interval, start, value, value, value, value, 7, "test", revision, flags)


def daily(close: str, day: date = DAY, who: InstrumentId = INFY, revision: int = 0) -> TimeBar:
    start = datetime.combine(day, OPEN, IST)
    return bar(close, start, interval="1d", who=who, revision=revision)


def closes(bars: list[TimeBar]) -> list[Decimal]:
    return [b.close for b in bars]


def data_files(folder: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in folder.rglob("*.parquet")}


@pytest.fixture
def store(tmp_path: Path) -> BarStore:
    return BarStore(tmp_path, synthetic=False)


@pytest.mark.parametrize("interval", ["1m", "1d"])
def test_decimals_and_times_come_back_exactly(store: BarStore, interval: str) -> None:
    moment = datetime(2026, 12, 21, 4, 30, 0, 123456, UTC)
    original = TimeBar(
        INFY,
        interval,
        moment.astimezone(IST),
        Decimal("0.0001"),
        Decimal("99999999999999.9999"),
        Decimal("0.0001"),
        Decimal("1234.5670"),
        2**62,
        "test",
        3,
        frozenset({Flag.GAP, Flag.LATE}),
    )
    store.write([original])
    assert store.read(interval) == [original]
    assert store.read(interval)[0].start.utcoffset() == timedelta(0)
    (path,) = data_files(store.root)
    schema = pq.read_schema(path)
    assert schema.field("close").type == pa.decimal128(18, 4)
    assert schema.field("start").type == pa.timestamp("us", tz="UTC")


@pytest.mark.parametrize("make", [bar, daily])
def test_a_correction_leaves_the_old_version_as_it_was(
    store: BarStore, make: Callable[..., TimeBar]
) -> None:
    interval = make("1").interval
    empty = store.dataset_version(interval)
    store.write([make("100"), make("50", who=TCS)])
    first = store.dataset_version(interval)
    before = data_files(store.root)
    store.write([make("101", revision=1)])
    second = store.dataset_version(interval)

    assert len({empty, first, second}) == 3
    assert closes(store.read(interval)) == closes(store.read(interval, version=second))
    assert closes(store.read(interval)) == [Decimal(101), Decimal(50)]
    assert closes(store.read(interval, version=first)) == [Decimal(100), Decimal(50)]
    assert store.read(interval, version=empty) == []
    after = data_files(store.root)
    assert {p: after[p] for p in before} == before and len(after) == len(before) + 1


def test_old_versions_survive_compact(store: BarStore) -> None:
    versions = []
    for close, revision in (("1", 0), ("2", 1), ("3", 2)):
        store.write([bar(close, revision=revision)])
        versions.append(store.dataset_version("1m"))
    store.compact("1m", DAY)
    store.write([bar("4", revision=3)])
    store.compact("1m", DAY)
    assert closes(store.read("1m")) == [Decimal(4)]
    for version, close in zip(versions, (1, 2, 3), strict=True):
        assert closes(store.read("1m", version=version)) == [Decimal(close)]
    again = BarStore(store.root.parents[1], synthetic=False)
    assert closes(again.read("1m", version=versions[0])) == [Decimal(1)]
    store.verify()


def test_writing_nothing_new_keeps_the_daily_version(store: BarStore) -> None:
    store.write([daily("100")])
    before, stamp = store.dataset_version("1d"), store.stamp("1d")
    assert store.write([daily("100")]) == 0
    assert (store.dataset_version("1d"), store.stamp("1d")) == (before, stamp)
    store.write([daily("100", FRIDAY)])
    assert store.stamp("1d") != stamp


def test_daily_frame_and_table_read_old_versions(store: BarStore) -> None:
    store.write([daily("100")])
    first = store.dataset_version("1d")
    store.write([daily("101.05", revision=1)])
    assert store.daily_frame()["close"].tolist() == [pytest.approx(101.05)]
    assert store.daily_frame(version=first)["close"].tolist() == [100.0]
    assert store.read_table("1d", version=first)["close"].to_pylist() == [Decimal(100)]


def test_many_small_writes_can_all_be_read_back(store: BarStore) -> None:
    versions = []
    for minute in range(150):
        store.write([bar(str(minute + 1), at("09:15:00") + timedelta(minutes=minute))])
        versions.append(store.dataset_version("1m"))
    fresh = BarStore(store.root.parents[1], synthetic=False)
    for count in (1, 64, 65, 66, 129, 130, 150):
        assert len(fresh.read("1m", version=versions[count - 1])) == count
    # A manifest must not repeat the whole list each time, or a year of minutes fills the disk.
    sizes = sorted(p.stat().st_size for p in (store.root / "1m" / "manifests").iterdir())
    assert sizes[len(sizes) // 2] < 1000
    fresh.verify()


@pytest.mark.parametrize("make", [bar, daily])
@pytest.mark.parametrize("already", [0, 1])
@pytest.mark.parametrize("crash_at", ["manifest", "current"])
def test_a_crash_before_publishing_keeps_the_last_version(
    store: BarStore,
    monkeypatch: pytest.MonkeyPatch,
    make: Callable[..., TimeBar],
    already: int,
    crash_at: str,
) -> None:
    interval = make("1").interval
    if already:
        store.write([make("100")])
    old = store.dataset_version(interval)

    def crash(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        if crash_at == "manifest":
            patch.setattr(Manifests, "publish", crash)
        else:
            patch.setattr(Manifests, "_point_to", crash)
        with pytest.raises(KeyboardInterrupt):
            store.write([make("200", revision=1)])

    again = BarStore(store.root.parents[1], synthetic=False)
    assert again.dataset_version(interval) == old
    assert closes(again.read(interval)) == [Decimal(100)] * already
    again.verify()
    again.write([make("200", revision=1)])
    assert closes(again.read(interval)) == [Decimal(200)]
    assert closes(again.read(interval, version=old)) == [Decimal(100)] * already
    assert not list(store.root.rglob("*.tmp"))


def test_a_process_killed_while_writing_leaves_a_usable_store(tmp_path: Path) -> None:
    script = """
import os, sys
from datetime import datetime, UTC
from decimal import Decimal
from harness_market import BarStore, InstrumentId, TimeBar
real, calls = os.replace, 0
def replace(a, b):
    global calls
    calls += 1
    if calls == int(sys.argv[2]):
        os._exit(9)
    real(a, b)
os.replace = replace
one = Decimal(1)
when = datetime(2026, 12, 21, 4, 30, tzinfo=UTC)
bar = TimeBar(InstrumentId("NSE:INFY"), "1m", when, one, one, one, one, 1, "test")
BarStore(sys.argv[1], synthetic=False).write([bar])
"""
    for step in range(1, 6):
        folder = tmp_path / str(step)
        done = subprocess.run([sys.executable, "-c", script, str(folder), str(step)], check=False)  # noqa: S603
        assert done.returncode == 9
        store = BarStore(folder, synthetic=False)
        assert store.read("1m") == []
        store.verify()
        store.write([bar("5")])
        assert closes(store.read("1m")) == [Decimal(5)]


def test_one_failing_bar_publishes_nothing_of_its_batch(store: BarStore) -> None:
    store.write([bar("1")])
    before = store.dataset_version("1m")
    with pytest.raises(pa.ArrowInvalid):
        store.write([bar("2", at("10:01:00", FRIDAY)), bar("1e15", at("10:01:00"))])
    assert store.dataset_version("1m") == before and len(store.read("1m")) == 1


@pytest.mark.parametrize("kind", ["*.parquet", "*.json", "CURRENT"])
def test_verify_fails_on_one_changed_byte(store: BarStore, kind: str) -> None:
    for day in (FRIDAY, DAY):
        store.write([daily("100", day)])
    store.write([bar("1")])
    assert store.verify() == 3
    for path in list(store.root.rglob(kind)):
        good = path.read_bytes()
        path.write_bytes(good[:20] + bytes([good[20] ^ 1]) + good[21:])
        with pytest.raises(DamagedStore):
            store.verify()
        path.write_bytes(good)
    store.verify()


@pytest.mark.parametrize("kind", ["*.parquet", "*.json", "CURRENT"])
def test_verify_fails_on_a_missing_file(store: BarStore, kind: str) -> None:
    store.write([daily("100", FRIDAY)])
    store.write([daily("100")])
    for path in list(store.root.rglob(kind)):
        good = path.read_bytes()
        path.unlink()
        with pytest.raises(DamagedStore):
            BarStore(store.root.parents[1], synthetic=False).verify()
        path.write_bytes(good)
    store.verify()


def test_damaged_prices_are_not_copied_into_a_new_version(store: BarStore) -> None:
    store.write([daily("100")])
    (path,) = data_files(store.root)
    other = BarStore(store.root / "elsewhere", synthetic=False)
    other.write([daily("999")])
    (wrong,) = data_files(other.root)
    path.write_bytes(wrong.read_bytes())
    with pytest.raises(DamagedStore):
        store.write([daily("101", FRIDAY)])


@pytest.mark.parametrize("version", ["", "nonsense", "../CURRENT", "0" * 64])
def test_an_unknown_version_is_refused(store: BarStore, version: str) -> None:
    store.write([daily("100")])
    with pytest.raises(UnknownVersion):
        store.read("1d", version=version)


def test_the_kind_of_prices_is_part_of_the_version(tmp_path: Path) -> None:
    stores = [BarStore(tmp_path, synthetic=False, adjusted=a) for a in (False, True)]
    for one in stores:
        one.write([daily("100")])
    assert stores[0].dataset_version("1d") != stores[1].dataset_version("1d")


def test_filters_match_a_full_read(store: BarStore) -> None:
    days = [LAST_YEAR, FRIDAY, DAY]
    store.write([daily("1", d, who) for d in days for who in (INFY, TCS)])
    store.write([bar("1", at("00:00:00", d)) for d in days])
    store.write([bar("1", at("23:59:59", d)) for d in days])
    for interval in ("1d", "1m"):
        everything = store.read(interval)
        for start in (None, date.min, *days):
            for end in (None, date.max, *days):
                wanted = [
                    b
                    for b in everything
                    if (start or date.min) <= b.start.astimezone(IST).date() <= (end or date.max)
                    and b.instrument == INFY
                ]
                assert store.read(interval, [INFY], start, end) == wanted
    assert store.read("1d", []) == []


def test_a_bar_and_its_correction_in_one_write(store: BarStore) -> None:
    store.write([bar("1"), bar("2", revision=1)])
    store.write([daily("1"), daily("2", revision=1)])
    assert closes(store.read("1m")) == closes(store.read("1d")) == [Decimal(2)]


def test_a_gap_never_replaces_a_whole_bar_at_any_revision(store: BarStore) -> None:
    gap = frozenset({Flag.GAP})
    store.write([bar("1")])
    store.write([bar("2", revision=5, flags=gap)])
    assert closes(store.read("1m")) == [Decimal(1)]
    store.compact("1m", DAY)
    assert closes(store.read("1m")) == [Decimal(1)]
    store.write([bar("3", at("10:01:00"), flags=gap)])
    store.write([bar("4", at("10:01:00"))])
    assert closes(store.read("1m")) == [Decimal(1), Decimal(4)]


def test_files_from_before_manifests_are_kept(store: BarStore) -> None:
    store.write([daily("100"), bar("1")])
    for interval, old in (("1d", "2026.parquet"), ("1m", "2026-12-21/00001-000001.parquet")):
        (path,) = data_files(store.root / interval)
        target = store.root / "old" / interval / old
        target.parent.mkdir(parents=True)
        path.rename(target)
    old_root = store.root.parents[1] / "moved"
    (old_root / "real").mkdir(parents=True)
    (store.root / "old").rename(old_root / "real" / "raw")

    moved = BarStore(old_root, synthetic=False)
    first = moved.dataset_version("1d")
    assert closes(moved.read("1d")) == [Decimal(100)] and closes(moved.read("1m")) == [Decimal(1)]
    moved.write([daily("101", revision=1), bar("2", revision=1)])
    assert closes(moved.read("1d")) == [Decimal(101)] and closes(moved.read("1m")) == [Decimal(2)]
    assert closes(moved.read("1d", version=first)) == [Decimal(100)]
    moved.verify()


def test_two_stores_on_one_folder_lose_nothing(tmp_path: Path) -> None:
    def write(number: int) -> None:
        mine = BarStore(tmp_path, synthetic=False)
        for step in range(10):
            mine.write([bar("1", at("10:00:00") + timedelta(minutes=number * 10 + step))])
            if step == 5:
                mine.compact("1m", DAY)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(write, range(4)))
    store = BarStore(tmp_path, synthetic=False)
    assert len(store.read("1m")) == 40
    store.verify()


def test_a_history_pinned_to_a_version_keeps_giving_the_same_answer(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    store.write([_pinned_bar(100)])
    pinned = StoredHistory(store, version=store.dataset_version("1d"))
    latest = StoredHistory(store)
    store.write([_pinned_bar(200)])
    assert pinned.bars("INFY")[0][0].close == 100
    assert latest.bars("INFY")[0][0].close == 200


def _pinned_bar(value: int) -> TimeBar:
    money = Decimal(value)
    start = datetime(2026, 12, 21, 9, 15, tzinfo=IST)
    return TimeBar(InstrumentId("NSE:INFY"), "1d", start, money, money, money, money, 1, "test")
