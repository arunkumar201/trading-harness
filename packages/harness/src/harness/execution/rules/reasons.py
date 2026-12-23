"""Why an order that could have filled didn't, or didn't in full."""

from __future__ import annotations

from enum import StrEnum


class BlockReason(StrEnum):
    """The names are stable, because reports count them."""

    NOT_LISTED = "NOT_LISTED"
    HALTED = "HALTED"
    UPPER_BAND = "UPPER_BAND"
    LOWER_BAND = "LOWER_BAND"
    OUTSIDE_BAND = "OUTSIDE_BAND"
    """No trade can happen at such a price, so it must be a wrong one."""
    NOT_SETTLED = "NOT_SETTLED"
    VOLUME_LIMIT = "VOLUME_LIMIT"
    VOLUME_UNKNOWN = "VOLUME_UNKNOWN"


__all__ = ["BlockReason"]
