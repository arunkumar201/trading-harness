import numpy as np
import pytest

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
