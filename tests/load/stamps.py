"""Collects how long each step took, in memory of one fixed size, and how much got lost."""

from __future__ import annotations

import json
import math
import os
import resource
import signal
import time
from collections import Counter
from pathlib import Path
from typing import Any

_FINE = 200  # buckets per factor e, so a percentile is within 0.25% of the true one


class Times:
    """Seconds, counted in buckets. A long run takes no more memory than a short one."""

    def __init__(self) -> None:
        self._buckets: Counter[int] = Counter()
        self._most = 0.0

    def add(self, seconds: float) -> None:
        self._buckets[round(math.log(max(seconds, 1e-6)) * _FINE)] += 1
        self._most = max(self._most, seconds)

    def summary(self) -> dict[str, float]:
        """In milliseconds. Empty when nothing was timed."""
        count = sum(self._buckets.values())
        if not count:
            return {"count": 0}
        found: dict[str, float] = {"count": count}
        ordered = sorted(self._buckets.items())
        for name, share in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99)):
            left = math.ceil(count * share)
            for bucket, amount in ordered:
                left -= amount
                if left <= 0:
                    found[f"{name}_ms"] = round(math.exp(bucket / _FINE) * 1000, 3)
                    break
        found["max_ms"] = round(self._most * 1000, 3)
        return found


class Recorder:
    """One per process. SIGUSR1 starts the measurement and SIGUSR2 writes what it found."""

    def __init__(self) -> None:
        self._begin()

    def _begin(self, *_: object) -> None:
        self.times: dict[str, Times] = {}
        self.counts: Counter[str] = Counter()
        self._cpu, self._wall = _cpu_seconds(), time.monotonic()

    def add(self, step: str, seconds: float) -> None:
        if step not in self.times:
            self.times[step] = Times()
        self.times[step].add(seconds)

    def listen(self, path: Path) -> None:
        def write(*_: object) -> None:
            found = {
                "steps": {step: times.summary() for step, times in self.times.items()},
                "counts": dict(self.counts),
                "cpu_percent": self._cpu_percent(),
            }
            unfinished = path.with_suffix(".part")
            unfinished.write_text(json.dumps(found))
            os.replace(unfinished, path)

        signal.signal(signal.SIGUSR1, self._begin)
        signal.signal(signal.SIGUSR2, write)

    def _cpu_percent(self) -> float:
        """Of one processor."""
        used = _cpu_seconds() - self._cpu
        return round(100 * used / (time.monotonic() - self._wall), 1)


def _cpu_seconds() -> float:
    used: Any = resource.getrusage(resource.RUSAGE_SELF)
    return float(used.ru_utime + used.ru_stime)
