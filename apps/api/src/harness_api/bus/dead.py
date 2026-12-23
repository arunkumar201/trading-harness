"""Lists the messages that a consumer gave up on, and sends them again.

python -m harness_api.bus.dead --topic orders
python -m harness_api.bus.dead --topic orders --replay 1766480000000-0
python -m harness_api.bus.dead --topic orders --replay all
"""

from __future__ import annotations

import argparse
import asyncio
import sys

import orjson

from harness_api.bus.interface import TOPICS, Bus, DeadLetter, Topic
from harness_api.bus.streams import RedisBus
from harness_api.settings import Settings


def _line(letter: DeadLetter) -> str:
    # JSON, because an error can quote text from outside and a terminal obeys control characters.
    return orjson.dumps(
        {
            "id": letter.id,
            "consumer": letter.consumer,
            "tries": letter.tries,
            "error": letter.error,
            "event": letter.data.decode(errors="replace"),
        }
    ).decode()


async def show_or_replay(bus: Bus, topic: Topic, replay: list[str]) -> int:
    letters = await bus.dead(topic)
    if replay == ["all"]:
        replay = [letter.id for letter in letters]
    elif missing := set(replay) - {letter.id for letter in letters}:
        print(f"No dead letter {', '.join(sorted(missing))} in {topic}", file=sys.stderr)
        return 1
    elif not replay:
        for letter in letters:
            print(_line(letter))
        print(f"Dead letters in {topic}: {len(letters)}", file=sys.stderr)
        return 0
    for letter in letters:
        if letter.id in replay:
            await bus.replay(topic, letter)
            print(f"Sent again: {letter.id}")
    return 0


async def _main(topic: Topic, replay: list[str]) -> int:
    url = Settings().redis_url
    if url is None:
        print("Set REDIS_URL first", file=sys.stderr)
        return 1
    bus = RedisBus.from_url(url.get_secret_value())
    try:
        return await show_or_replay(bus, topic, replay)
    finally:
        await bus.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        prog="python -m harness_api.bus.dead",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--topic", choices=TOPICS, required=True)
    parser.add_argument("--replay", nargs="+", metavar="ID", default=[], help="ids, or: all")
    options = parser.parse_args()
    sys.exit(asyncio.run(_main(options.topic, options.replay)))
