"""The rules that pick the leads of one session."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from harness.market import Panel
from harness_market.announcements import Announcement

from harness_analysis.leads.types import Picks


def pick(panel: Panel, day: date, announcements: Sequence[Announcement] = ()) -> Picks:
    """No rule yet."""
    return Picks()
