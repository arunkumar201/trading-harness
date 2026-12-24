"""Every feature that can weigh in a forecast has plain words for a person."""

from __future__ import annotations

import pytest

from harness_prediction import feature_words
from harness_prediction.features import FEATURES


@pytest.mark.parametrize("name", FEATURES)
def test_every_feature_has_words_of_its_own(name: str) -> None:
    words = feature_words(name)
    assert "_" not in words
    assert words.lower() != name.replace("_", " ")


def test_no_two_features_read_the_same() -> None:
    assert len({feature_words(name) for name in FEATURES}) == len(FEATURES)


def test_an_unknown_feature_keeps_its_name() -> None:
    assert feature_words("old_input_7") == "Old input 7"
