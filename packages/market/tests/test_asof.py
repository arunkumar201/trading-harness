import csv
import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from harness.domain import Coverage
from harness_market import (
    AsOfView,
    BarStore,
    IndexHistory,
    IndexMembership,
    IndexSpan,
    InstrumentId,
    InstrumentMaster,
    InstrumentVersion,
    TimeBar,
)
from harness_market.corporate_actions import ActionType, CorporateAction, adjust
from harness_market.session import IST
from hypothesis import given, settings
from hypothesis import strategies as st

A, B, C, D = (InstrumentId(f"NSE:{name}") for name in ("ALPHA", "BETA", "GAMMA", "DELTA"))


def day(number: int) -> date:
    return date(2026, 1, number)


def evening(number: int) -> datetime:
    return datetime(2026, 1, number, 18, tzinfo=IST)


def stay(
    who: InstrumentId, first: int, last: int | None, known: int, **changes: object
) -> IndexMembership:
    until = None if last is None else day(last)
    record = IndexMembership("MADE UP 3", who, day(first), until, evening(known), "test")
    return replace(record, **changes)


# Beta is dropped and Gamma is delisted. Delta joins for Beta, announced five days before.
RECORDS = [
    *(stay(who, 2, None, 1) for who in (A, B, C)),
    stay(B, 2, 14, 10),
    stay(D, 15, None, 10),
    stay(C, 2, 20, 19),
]
HISTORY = IndexHistory(RECORDS, [IndexSpan("Made up 3", day(2), day(25), "test")])


def members(on: int, known: int, history: IndexHistory = HISTORY) -> set[InstrumentId]:
    return set(history.index_members("made up  3", day(on), evening(known)).members)


def test_asof_a_past_day_never_shows_a_later_member() -> None:
    assert members(9, 9) == {A, B, C}
    assert members(14, 30) == {A, B, C}
    assert members(15, 30) == {A, C, D}
    assert members(21, 30) == {A, D}


def test_asof_a_change_is_unknown_until_it_is_announced() -> None:
    assert members(15, 9) == {A, B, C}
    assert members(15, 10) == {A, C, D}


def test_asof_coverage_comes_with_every_answer() -> None:
    def coverage(index: str, on: int, known: int) -> Coverage:
        return HISTORY.index_members(index, day(on), evening(known)).coverage

    assert coverage("Made up 3", 5, 5) is Coverage.COMPLETE
    assert coverage("Made up 3", 15, 10) is Coverage.PARTIAL  # still to come
    assert coverage("Made up 3", 26, 30) is Coverage.PARTIAL  # after the span
    assert coverage("Made up 3", 1, 30) is Coverage.NONE
    assert coverage("Made up 3", 5, 1) is Coverage.PARTIAL
    assert coverage("Another", 5, 5) is Coverage.NONE
    answer = HISTORY.index_members("Made up 3", day(5), evening(5))
    assert (answer.first_covered, answer.sources) == (day(2), ("test",))


def test_asof_a_withdrawn_announcement_is_forgotten() -> None:
    history = IndexHistory([*RECORDS, stay(D, 15, None, 12, withdrawn=True)])
    assert D in members(16, 11, history)
    assert D not in members(16, 12, history)


@pytest.mark.parametrize(
    "bad",
    [
        stay(A, 5, None, 5),  # already in
        stay(A, 2, None, 1, source="other"),  # two records at one moment
        stay(D, 20, 18, 1),
        stay(D, 2, 3, 1, source=" "),
        stay(D, 2, 3, 1, available_at=datetime(2026, 1, 1)),
    ],
)
def test_asof_bad_membership_records_are_refused(bad: IndexMembership) -> None:
    with pytest.raises(ValueError):
        IndexHistory([*RECORDS, bad])


def test_asof_membership_files_round_trip(tmp_path: Path) -> None:
    rows, spans = tmp_path / "members.csv", tmp_path / "spans.csv"
    HISTORY.to_csv(rows, spans)
    again = IndexHistory.from_csv(rows, spans)
    assert (again.records, again.spans) == (HISTORY.records, HISTORY.spans)
    assert IndexHistory.from_csv(rows).spans == []
    with rows.open("a") as handle:
        csv.writer(handle).writerow(["X", "NSE:A", "soon", "", evening(1).isoformat(), "test", ""])
    with pytest.raises(ValueError, match="line 8"):
        IndexHistory.from_csv(rows)


@given(
    base=st.lists(
        st.tuples(st.sampled_from([A, B, C, D]), st.integers(1, 9), st.integers(1, 25)),
        max_size=6,
        unique_by=lambda row: row[0],
    ),
    who=st.sampled_from([A, B, C, D]),
    last=st.integers(10, 28),
    later=st.integers(26, 28),
    on=st.integers(1, 28),
    known=st.integers(1, 25),
)
def test_asof_a_later_fact_never_changes_an_earlier_answer(
    base: list[tuple[InstrumentId, int, int]],
    who: InstrumentId,
    last: int,
    later: int,
    on: int,
    known: int,
) -> None:
    records = [stay(w, first, None, at) for w, first, at in base]
    first = next((f for w, f, _ in base if w == who), 9)  # corrects the stay it finds
    spans = [IndexSpan("MADE UP 3", day(1), day(28), "test")]
    before = IndexHistory(records, spans)
    after = IndexHistory([*records, stay(who, first, last, later)], spans)
    ask = ("MADE UP 3", day(on), evening(known))
    assert before.index_members(*ask) == after.index_members(*ask)


# ---- prices ------------------------------------------------------------------------------------


class Now:
    def __init__(self) -> None:
        self.at = evening(1)

    def __call__(self) -> datetime:
        return self.at


def bar(number: int, close: str, who: InstrumentId = A, revision: int = 0) -> TimeBar:
    value = Decimal(close)
    start = datetime(2026, 1, number, 9, 15, tzinfo=IST)
    return TimeBar(who, "1d", start, value, value, value, value, 10, "test", revision)


@pytest.fixture
def now() -> Now:
    return Now()


@pytest.fixture
def store(tmp_path: Path, now: Now) -> BarStore:
    return BarStore(tmp_path, synthetic=False, clock=now)


def closes(store: BarStore, at: datetime, who: InstrumentId = A) -> list[str]:
    return [f"{b.close:.0f}" for b in AsOfView(at, prices=store).bars([who])]


def test_asof_a_price_corrected_on_day_5_is_the_old_one_on_day_3(store: BarStore, now: Now) -> None:
    for number in (1, 2, 3):
        now.at = evening(number)
        store.write([bar(number, "100")])
    now.at = evening(5)
    store.write([bar(2, "90", revision=1), bar(5, "100")])

    assert closes(store, evening(3)) == ["100", "100", "100"]
    assert closes(store, evening(5)) == ["100", "90", "100", "100"]
    assert closes(store, evening(5) - timedelta(seconds=1)) == ["100"] * 4
    assert closes(store, datetime(2026, 1, 3, 12, tzinfo=IST)) == ["100", "100"]  # not finished


def test_asof_history_loaded_later_is_visible_with_its_first_value(
    store: BarStore, now: Now
) -> None:
    now.at = evening(20)
    store.write([bar(1, "100"), bar(2, "100")])
    now.at = evening(21)
    store.write([bar(1, "50", B)])
    now.at = evening(22)
    store.write([bar(1, "90", revision=1), bar(1, "40", B, revision=1)])

    assert closes(store, evening(1)) == ["100"]
    assert closes(store, evening(2), B) == ["50"]
    assert closes(store, evening(22)) == ["90", "100"]


def test_asof_a_correction_without_a_time_waits_for_the_next_write(
    store: BarStore, now: Now, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Manifests from before ``published_at``.
    real = json.dumps

    def without_time(content: dict[str, object], **options: object) -> str:
        return real({k: v for k, v in content.items() if k != "published_at"}, **options)

    with monkeypatch.context() as patch:
        patch.setattr("harness_market.manifest.json.dumps", without_time)
        store.write([bar(1, "100")])
        store.write([bar(1, "90", revision=1)])
    now.at = evening(5)
    store.write([bar(5, "100")])

    assert closes(store, evening(4)) == ["100"]
    assert closes(store, evening(5)) == ["90", "100"]
    store.verify()


def test_asof_refuses_adjusted_prices_and_naive_times(tmp_path: Path, store: BarStore) -> None:
    with pytest.raises(ValueError, match="raw store"):
        AsOfView(evening(1), prices=BarStore(tmp_path, synthetic=False, adjusted=True))
    with pytest.raises(ValueError, match="time zone"):
        AsOfView(datetime(2026, 1, 1), prices=store)


def test_asof_daily_gives_the_core_bars(store: BarStore) -> None:
    store.write([bar(1, "100.5")])
    (made,) = AsOfView(evening(1), prices=store).daily([A], day(1), day(3))
    assert (made.instrument_id, made.close, made.provider) == (A, Decimal("100.5"), "test")


# ---- instruments and actions -------------------------------------------------------------------

GAMMA = InstrumentVersion(
    instrument_uid="U3",
    exchange="NSE",
    symbol="GAMMA",
    isin="INE000A01003",
    name="Gamma",
    series="EQ",
    sector=None,
    tick_size=Decimal("0.05"),
    lot_size=1,
    circuit_band_pct=Decimal(20),
    valid_from=day(1),
    valid_to=day(20),
    source="test",
)


def test_asof_a_delisting_is_not_known_before_it_happens(store: BarStore) -> None:
    later = replace(GAMMA, instrument_uid="U4", symbol="DELTA", valid_from=day(15), valid_to=None)

    def view(number: int) -> AsOfView:
        return AsOfView(evening(number), prices=store, instruments=[GAMMA, later], indices=HISTORY)

    (known,) = view(10).master.versions
    assert (known.symbol, known.valid_to) == ("GAMMA", None)
    assert {i.symbol for i in view(20).instruments()} == {"GAMMA", "DELTA"}
    assert {i.symbol for i in view(21).instruments()} == {"DELTA"}
    assert C in view(20).index_members("MADE UP 3", day(20)).members
    assert C not in view(21).index_members("MADE UP 3", day(21)).members


def test_asof_a_corrected_instrument_keeps_both_versions(store: BarStore, tmp_path: Path) -> None:
    fixed = replace(GAMMA, lot_size=5, available_at=evening(5))

    def lot(number: int) -> int:
        view = AsOfView(evening(number), prices=store, instruments=[fixed, GAMMA])
        return view.master.resolve("NSE", "GAMMA", day(2)).lot_size

    assert (lot(4), lot(5)) == (1, 5)
    path = tmp_path / "master.csv"
    InstrumentMaster([fixed]).to_csv(path)
    assert InstrumentMaster.from_csv(path).versions == [fixed]
    rows = [line.rsplit(",", 1)[0] for line in path.read_text().splitlines()]
    path.write_text("\n".join(rows))  # a file from before the column
    assert InstrumentMaster.from_csv(path).versions == [replace(fixed, available_at=None)]


def test_asof_a_corrected_action_keeps_both_versions(store: BarStore) -> None:
    first = CorporateAction(
        instrument=A,
        type=ActionType.SPLIT,
        ex_date=day(3),
        record_date=None,
        announced_at=evening(1),
        available_at=evening(1),
        source="test",
        ratio=(2, 1),
        action_id="split-1",
    )
    fixed = replace(first, ex_date=day(2), ratio=(5, 1), available_at=evening(5))
    store.write([bar(1, "100"), bar(4, "50")])

    def adjusted(number: int) -> list[Decimal]:
        view = AsOfView(evening(number), prices=store, actions=[fixed, first])
        series = adjust(view.bars([A]), view.actions, view.at, include_dividends=False)
        assert series == adjust(view.bars([A]), [fixed, first], view.at, include_dividends=False)
        return [b.close for b in series.bars]

    assert AsOfView(evening(1) - timedelta(hours=1), prices=store, actions=[first]).actions == []
    assert adjusted(4) == [50, 50]
    assert adjusted(5) == [20, 50]
    with pytest.raises(ValueError, match="together"):
        AsOfView(evening(9), prices=store, actions=[first, replace(first, ratio=(3, 1))])


def test_asof_versions_know_when_they_were_published(store: BarStore, now: Now) -> None:
    store.write([bar(1, "100")])
    times = [at for _, at in store._dataset("1d").versions()]
    assert times == [None, now.at.astimezone(UTC)]


# ---- a later fact never changes an earlier answer: the other three kinds of fact -----------------

CLOSES = st.integers(50, 60).map(str)
DATES = st.integers(1, 9)


@settings(max_examples=40, deadline=None)
@given(
    first=st.dictionaries(st.tuples(st.sampled_from([A, B]), DATES), CLOSES, min_size=1),
    fixes=st.lists(st.tuples(st.sampled_from([A, B]), DATES, CLOSES), max_size=6),
    ask=st.integers(1, 28),
)
def test_asof_a_later_correction_never_changes_an_earlier_price(
    first: dict[tuple[InstrumentId, int], str],
    fixes: list[tuple[InstrumentId, int, str]],
    ask: int,
) -> None:
    now = Now()
    with TemporaryDirectory() as folder:
        store = BarStore(Path(folder), synthetic=False, clock=now)

        def seen(at: int) -> list[TimeBar]:
            return AsOfView(evening(at), prices=store).bars([A, B])

        now.at = evening(10)
        store.write([bar(n, close, who) for (who, n), close in first.items()])
        earlier = {}
        for number, (who, n, close) in enumerate(fixes):
            if (who, n) not in first:
                continue
            now.at = evening(11 + number)
            store.write([bar(n, close, who, revision=1 + number)])
            earlier[11 + number] = seen(11 + number)
            assert [b.close for b in seen(9)] == [
                Decimal(first[key]) for key in sorted(first, key=lambda k: (str(k[0]), k[1]))
            ]
        for at, then in earlier.items():
            assert seen(at) == then  # every later correction left it alone
        assert all(b.start <= evening(ask) for b in seen(ask))


@given(
    lots=st.lists(st.integers(1, 50), min_size=1, max_size=4),
    ratios=st.lists(st.integers(2, 9), min_size=1, max_size=4),
    ask=st.integers(5, 14),
)
def test_asof_a_later_instrument_or_action_record_never_changes_an_earlier_answer(
    lots: list[int], ratios: list[int], ask: int
) -> None:
    with TemporaryDirectory() as folder:
        store = BarStore(Path(folder), synthetic=False)
        stocks = [
            replace(GAMMA, lot_size=lot, available_at=evening(5 + 2 * n))
            for n, lot in enumerate(lots)
        ]
        splits = [
            CorporateAction(
                instrument=A,
                type=ActionType.SPLIT,
                ex_date=day(3),
                record_date=None,
                announced_at=evening(1),
                available_at=evening(5 + 2 * n),
                source="test",
                ratio=(ratio, 1),
                action_id="split-1",
            )
            for n, ratio in enumerate(ratios)
        ]

        def answer(stocks: list[InstrumentVersion], splits: list[CorporateAction]) -> object:
            view = AsOfView(evening(ask), prices=store, instruments=stocks, actions=splits)
            return view.master.versions, view.actions

        assert answer(stocks, splits) == answer(
            [s for s in stocks if s.known_from() <= evening(ask)],
            [s for s in splits if s.available_at <= evening(ask)],
        )
        versions, actions = answer(stocks, splits)  # type: ignore[misc]
        newest = (ask - 5) // 2
        assert [v.lot_size for v in versions] == [lots[min(newest, len(lots) - 1)]]
        assert [a.ratio for a in actions] == [(ratios[min(newest, len(ratios) - 1)], 1)]
