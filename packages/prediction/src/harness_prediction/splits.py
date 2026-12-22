"""Time-ordered splits with purging and an embargo.

Purging removes training rows whose label looks into the test period. The embargo leaves extra
sessions unused, because neighbouring sessions are correlated even when labels do not overlap.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Fold:
    train: np.ndarray
    test: np.ndarray


def walk_forward_folds(
    session: np.ndarray,
    label_end: np.ndarray,
    calendar: np.ndarray,
    *,
    min_train: int,
    test_size: int,
    embargo: int,
    max_train: int | None = None,
) -> Iterator[Fold]:
    """Train on the past, test on the next block, then move forward.

    ``label_end`` is NaT for rows without a known outcome; those are never trained on.
    """
    if min_train < 1 or test_size < 1 or embargo < 0:
        raise ValueError("min_train and test_size must be positive and embargo not negative")
    at = np.searchsorted(calendar, session)
    known = ~np.isnat(label_end)
    end = np.where(known, np.searchsorted(calendar, label_end), len(calendar))
    first = int(at.min())
    start = first + min_train
    while start <= int(at.max()):
        train = known & (end < start - embargo)
        if max_train is not None:
            train &= at >= start - embargo - max_train
        test = (at >= start) & (at < start + test_size)
        if train.any() and test.any():
            yield Fold(np.flatnonzero(train), np.flatnonzero(test))
        start += test_size


def purged_blocks(
    session: np.ndarray, label_end: np.ndarray, calendar: np.ndarray, *, blocks: int, embargo: int
) -> Iterator[Fold]:
    """Split one training set into time blocks, holding out each in turn.

    Used only inside a training period, to get honest predictions for calibration. Rows whose
    label window overlaps the held-out block, or that follow it too closely, are removed.
    """
    at = np.searchsorted(calendar, session)
    end = np.searchsorted(calendar, label_end)
    for part in np.array_split(np.unique(at), blocks):
        if len(part) == 0:
            continue
        # A row stuck in a long suspension has a label that runs far past the block. Purging up
        # to its end would empty the training set, so leave that row out of this block instead.
        test = (at >= part[0]) & (at <= part[-1]) & (end <= part[-1] + 2 * max(embargo, 1))
        if not test.any():
            continue
        last = int(end[test].max())
        train = (end < part[0] - embargo) | (at > last + embargo)
        if train.any():
            yield Fold(np.flatnonzero(train), np.flatnonzero(test))
