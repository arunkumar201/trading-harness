import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from harness_prediction.splits import purged_blocks, walk_forward_folds

CALENDAR = np.arange("2024-01-01", "2024-07-19", dtype="datetime64[D]").astype("datetime64[ns]")
HORIZON = 7


@pytest.fixture
def rows():
    at = np.repeat(np.arange(len(CALENDAR)), 3)
    ends = np.append(CALENDAR, np.datetime64("NaT", "ns"))
    return at, CALENDAR[at], ends[np.minimum(at + HORIZON, len(CALENDAR))]


def test_walk_forward_never_trains_on_overlapping_labels(rows):
    at, session, end = rows
    folds = list(walk_forward_folds(session, end, CALENDAR, min_train=60, test_size=20, embargo=4))
    assert len(folds) == 7
    for fold in folds:
        assert at[fold.train].max() + HORIZON + 4 < at[fold.test].min()
        assert not np.isnat(end[fold.train]).any()
    tested = np.concatenate([f.test for f in folds])
    assert len(tested) == len(np.unique(tested))
    assert at[tested].min() == 60
    assert at[tested].max() == len(CALENDAR) - 1


def test_rolling_window_is_limited(rows):
    at, session, end = rows
    for fold in walk_forward_folds(
        session, end, CALENDAR, min_train=60, test_size=20, embargo=4, max_train=50
    ):
        assert at[fold.test].min() - at[fold.train].min() <= 54


def test_purged_blocks_leave_a_gap_on_both_sides(rows):
    at, session, end = rows
    keep = ~np.isnat(end)
    at = at[keep]
    for fold in purged_blocks(session[keep], end[keep], CALENDAR, blocks=3, embargo=4):
        first, last = at[fold.test].min(), at[fold.test].max()
        before = at[fold.train][at[fold.train] < first]
        after = at[fold.train][at[fold.train] > last]
        assert before.size == 0 or before.max() + HORIZON + 4 < first
        assert after.size == 0 or after.min() > last + HORIZON + 4


def test_one_long_suspension_does_not_purge_the_whole_training_set(rows):
    at, session, end = rows
    keep = ~np.isnat(end)
    at, session, end = at[keep], session[keep], end[keep].copy()
    stuck = 3 * 10  # one row early in the first block, sold only at the very end
    end[stuck] = CALENDAR[-1]
    first = next(purged_blocks(session, end, CALENDAR, blocks=3, embargo=4))
    assert at[first.test].min() == 0  # the first block is still held out
    assert len(first.train) > len(at) // 2
    assert stuck not in first.test  # it cannot be predicted without using overlapping rows


@st.composite
def labelled_rows(draw):
    """Rows over some sessions; a label ends at the horizon, later (suspension) or never (NaT)."""
    horizon = draw(st.integers(1, 30))
    count = draw(st.integers(20, 120))
    calendar = CALENDAR[:count]
    at = np.repeat(np.arange(count), 2)
    late = draw(st.lists(st.sampled_from([0, 0, 0, 1, 25]), min_size=len(at), max_size=len(at)))
    end = at + horizon + np.array(late)
    label_end = np.append(calendar, np.datetime64("NaT", "ns"))[np.minimum(end, count)]
    return at, calendar, label_end


def _assert_apart(at, end, fold, embargo):
    """No training label window touches a test label window, with the embargo between them."""
    first, last = at[fold.test], end[fold.test]
    for a, b in zip(at[fold.train], end[fold.train], strict=True):
        assert np.all((b + embargo < first) | (a > last + embargo))


@settings(max_examples=200, deadline=None)
@given(
    data=labelled_rows(),
    min_train=st.integers(1, 60),
    test_size=st.integers(1, 40),
    embargo=st.integers(0, 30),
    max_train=st.none() | st.integers(1, 60),
    blocks=st.integers(2, 10),
)
def test_no_training_label_overlaps_a_test_period(
    data, min_train, test_size, embargo, max_train, blocks
):
    at, calendar, label_end = data
    known = ~np.isnat(label_end)
    end = np.where(known, np.searchsorted(calendar, label_end), len(calendar))
    for fold in walk_forward_folds(
        calendar[at],
        label_end,
        calendar,
        min_train=min_train,
        test_size=test_size,
        embargo=embargo,
        max_train=max_train,
    ):
        assert known[fold.train].all()
        assert end[fold.train].max() + embargo < at[fold.test].min()
    at, end, label_end = at[known], end[known], label_end[known]
    for fold in purged_blocks(calendar[at], label_end, calendar, blocks=blocks, embargo=embargo):
        _assert_apart(at, end, fold, embargo)
