"""Canonical JSON and hash chaining, used by the audit log and the forecast record.

Each row's hash covers the row and the hash before it, so an edit made behind the database's back
breaks every later hash. This shows tampering; it doesn't stop someone who can rewrite the whole
file, so keep the newest hash somewhere else if that matters.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

GENESIS = "0" * 64


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def chain_hash(prev_hash: str, row: Mapping[str, Any]) -> str:
    return hashlib.sha256(f"{prev_hash}\n{canonical_json(row)}".encode()).hexdigest()
