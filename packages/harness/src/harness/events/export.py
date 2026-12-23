"""Writes the JSON Schema and an example of every event.

    python -m harness.events.export docs/events

It writes nothing when a published event changed in a way that breaks its consumers.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from harness.events.catalogue import EVENTS, envelope_type
from harness.events.examples import EXAMPLES

_NOTES = {"title", "description"}
"""For people, so a change to them breaks nobody."""


def schema(kind: str) -> dict[str, Any]:
    """The JSON Schema of the whole event, envelope included."""
    made = envelope_type(EVENTS[kind]).model_json_schema()
    made["properties"]["type"] = {"const": kind, "type": "string"}
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **made, "title": kind}


def breaking_changes(old: Any, new: Any, path: str = "") -> list[str]:
    """What changed from one schema to the next, apart from new optional fields and notes."""
    if isinstance(old, dict) and isinstance(new, dict):
        found = []
        for key in sorted((old.keys() | new.keys()) - _NOTES):
            here = f"{path}/{key}"
            if key not in old or key not in new:
                found.append(f"{here} was {'removed' if key in old else 'added'}")
            elif key in ("properties", "$defs"):
                # The keys here are names, so "title" may be one. A new name is fine: a new field
                # that isn't optional also shows up in "required".
                for name, was in old[key].items():
                    if name in new[key]:
                        found += breaking_changes(was, new[key][name], f"{here}/{name}")
                    else:
                        found.append(f"{here}/{name} was removed")
            elif key == "required":
                if set(old[key]) != set(new[key]):
                    found.append(f"{here} changed from {sorted(old[key])} to {sorted(new[key])}")
            else:
                found += breaking_changes(old[key], new[key], here)
        return found
    return [] if old == new else [f"{path} changed from {old} to {new}"]


def problems(folder: Path, schemas: Mapping[str, Any]) -> list[str]:
    """How ``schemas`` would break the consumers of those already in ``folder``."""
    found = []
    for file in sorted((folder / "schemas").glob("*.json")):
        kind = file.stem
        if kind not in schemas:
            found.append(f"{kind} is gone. Delete {file.name} once nothing sends or reads it.")
            continue
        old = json.loads(file.read_text(encoding="utf-8"))
        found += [f"{kind}: {change}" for change in breaking_changes(old, schemas[kind])]
    return found


def write(folder: Path) -> None:
    for name, contents in (
        ("schemas", {kind: schema(kind) for kind in EVENTS}),
        ("examples", {kind: made.model_dump(mode="json") for kind, made in EXAMPLES.items()}),
    ):
        (folder / name).mkdir(parents=True, exist_ok=True)
        for kind, content in contents.items():
            text = json.dumps(content, indent=2, ensure_ascii=False) + "\n"
            (folder / name / f"{kind}.json").write_text(text, encoding="utf-8")


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print("Usage: python -m harness.events.export FOLDER", file=sys.stderr)
        return 2
    folder = Path(arguments[0])
    if found := problems(folder, {kind: schema(kind) for kind in EVENTS}):
        print("Nothing written. Make a new version for these changes:", *found, sep="\n  ")
        return 1
    write(folder)
    print(f"Wrote {len(EVENTS)} events to {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
