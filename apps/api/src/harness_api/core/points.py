"""Named places where a test can stop the process, to see what a crash there leaves behind.

Nothing in the app registers a hook, so here ``reach`` does nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, get_args

Point = Literal["before_commit", "after_commit", "after_submit", "before_publish", "after_publish"]
"""``after_submit`` is when the execution adapter has an order and its answer isn't saved yet."""
POINTS: tuple[Point, ...] = get_args(Point)

hooks: dict[Point, Callable[[], None]] = {}


def reach(point: Point) -> None:
    if (hook := hooks.get(point)) is not None:
        hook()


__all__ = ["POINTS", "Point", "hooks", "reach"]
