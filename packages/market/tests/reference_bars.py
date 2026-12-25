"""A second bar builder for the recorded sample day, written from the design in issue #68.

It uses the standard library only, nothing of ``harness_market``, so the two can disagree.
To write ``sample_day_bars.txt`` again, from ``packages/market``:

    uv run --all-packages python tests/reference_bars.py

The rules: a one-minute bar covers [start, end) in exchange time. It is closed once its stock has
traded at or after ``end``, or the clock (when a trade is received) reaches ``end`` plus 2 seconds.
A trade for a closed bar is a correction. Larger bars are made from one-minute bars, counted from
09:15. A minute without a trade has no bar. A trade sent twice counts once. The two planted faults
that leave a wrong value in the data, taken from ``faults.txt``, are ``suspect``.

The day has no day volume, so volume is the sum of the trades and no feed reset can happen.
"""

import json
import re
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

DAY_FOLDER = Path(__file__).parents[2] / "harness/src/harness/sample/recorded_day"
EXPECTED_BARS = Path(__file__).with_name("sample_day_bars.txt")
IST = timezone(timedelta(hours=5, minutes=30))
MINUTE = timedelta(minutes=1)

Trade = dict[str, Any]


class Bar(NamedTuple):
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    revision: int
    flags: frozenset[str]

    def __str__(self) -> str:
        prices = " ".join(f"{p.normalize():f}" for p in self[:4])
        return f"{prices} v{self.volume} r{self.revision} {','.join(sorted(self.flags))}"


def trades() -> Iterator[Trade]:
    """In the order received, without repeats."""
    seen = set()
    for text in (DAY_FOLDER / "ticks.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(text)
        assert "day_volume" not in row, "volume would then be the rise of the day volume"
        if (row["instrument"], row["seq"]) not in seen:
            seen.add((row["instrument"], row["seq"]))
            yield row | {
                "at": datetime.fromisoformat(row["exchange_ts"]).astimezone(IST),
                "heard": datetime.fromisoformat(row["received_ts"]),
                "price": Decimal(row["price"]),
            }


def suspects() -> set[tuple[str, int]]:
    faults = (DAY_FOLDER / "faults.txt").read_text(encoding="utf-8")
    found = re.findall(r"(NSE:\w+) +(?:price_spike|future_time):.*\(seq (\d+)\)", faults)
    assert len(found) == 2
    return {(who, int(seq)) for who, seq in found}


def one_minute(members: Sequence[Trade], revision: int, odd: set[tuple[str, int]]) -> Bar:
    by_time = sorted(members, key=lambda t: t["at"])  # stable: equal times keep arrival order
    prices = [t["price"] for t in by_time]
    flags = {"synthetic" for t in members if t["synthetic"]}
    flags |= {"suspect" for t in members if (t["instrument"], t["seq"]) in odd}
    if revision:
        flags |= {"corrected", "late"}
    return Bar(
        prices[0],
        max(prices),
        min(prices),
        prices[-1],
        sum(t["quantity"] for t in members),
        revision,
        frozenset(flags),
    )


def merge(parts: Sequence[Bar]) -> Bar:
    return Bar(
        parts[0].open,
        max(p.high for p in parts),
        min(p.low for p in parts),
        parts[-1].close,
        sum(p.volume for p in parts),
        max(p.revision for p in parts),
        frozenset().union(*(p.flags for p in parts)),
    )


def reference_bars() -> str:
    on_time: dict[tuple[datetime, str], list[Trade]] = {}
    late: dict[tuple[datetime, str], list[Trade]] = {}
    newest: dict[str, datetime] = {}
    for trade in trades():
        who, at = trade["instrument"], trade["at"]
        start = at.replace(second=0, microsecond=0)
        end = start + MINUTE
        closed = (who in newest and newest[who] >= end) or trade["heard"] >= end + timedelta(0, 2)
        (late if closed else on_time).setdefault((start, who), []).append(trade)
        newest[who] = max(newest.get(who, at), at)
    # A late trade into a minute without a bar is not in this day: the rules above don't cover it.
    assert late.keys() <= on_time.keys()

    odd = suspects()
    out: list[str] = []
    minutes: dict[tuple[str, datetime], Bar] = {}
    for (start, who), members in sorted(on_time.items()):
        head = f"1m {who} {start:%H:%M}"
        bar = one_minute(members, 0, odd)
        out.append(f"{'closed':10} {head} {bar}")
        for revision, trade in enumerate(late.get((start, who), []), 1):
            members.append(trade)
            before, bar = bar, one_minute(members, revision, odd)
            out.append(f"{'correction':10} {head} {bar} was {before}")
        minutes[who, start] = bar

    for name, size in (("5m", 5), ("15m", 15), ("1h", 60), ("1d", 24 * 60)):
        groups: dict[tuple[str, datetime], list[Bar]] = {}
        for (who, start), bar in sorted(minutes.items()):
            opens = start.replace(hour=9, minute=15)
            first = opens + (start - opens) // (size * MINUTE) * (size * MINUTE)
            groups.setdefault((who, first), []).append(bar)
        for (who, first), parts in groups.items():
            bar = merge(parts)
            if name == "1d":
                bar = bar._replace(flags=bar.flags | {"derived"})
            out.append(f"{'bar':10} {name} {who} {first:%H:%M} {bar}")
    return "".join(row + "\n" for row in out)


if __name__ == "__main__":
    EXPECTED_BARS.write_bytes(reference_bars().encode())
