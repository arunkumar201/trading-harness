"""The exact prices behind each forecast, so that it can be made again later.

One file per input, named by its hash. Forecasts made from the same prices share a file.
"""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .data import MarketData
from .types import DataKind

_NAME = re.compile(r"[0-9a-f]{64}")
_FRAMES = ("bars", "members", "delistings")


class InputError(Exception):
    """The input of a forecast is missing, or is not what was saved."""


class InputStore:
    """Files under ``root``. A file is written once, and its hash is checked on every read."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def save(self, data: MarketData) -> str:
        """Returns the fingerprint of ``data``. Saving the same data again changes nothing."""
        name = data.fingerprint()
        target = self._path(name)
        if target.exists():
            return name
        self._root.mkdir(parents=True, exist_ok=True)
        staging = self._root / f".tmp-{uuid.uuid4().hex}"
        try:
            with staging.open("xb") as file:
                np.savez_compressed(file, **_arrays(data))
            staging.rename(target)
        finally:
            staging.unlink(missing_ok=True)
        return name

    def load(self, fingerprint: str) -> MarketData:
        try:
            content = self._path(fingerprint).read_bytes()
        except FileNotFoundError:
            raise InputError(f"the input {fingerprint} is not saved here") from None
        try:
            # Never pickle: loading one runs whatever code is inside it.
            with np.load(io.BytesIO(content), allow_pickle=False) as arrays:
                data = _market_data(arrays)
        except (ValueError, KeyError, OSError, EOFError, zipfile.BadZipFile) as error:
            raise InputError(f"the input {fingerprint} can't be read: {error}") from error
        if data.fingerprint() != fingerprint:
            raise InputError(f"the input {fingerprint} was changed after it was saved")
        return data

    def _path(self, fingerprint: str) -> Path:
        if not _NAME.fullmatch(fingerprint):
            raise InputError(f"not the hash of an input: {fingerprint[:80]!r}")
        return self._root / f"{fingerprint}.npz"


def _arrays(data: MarketData) -> dict[str, Any]:
    facts = {
        "kind": data.kind.value,
        "source": data.source,
        "point_in_time_universe": data.point_in_time_universe,
        "suspended": sorted(data.suspended),
        "real_moves": sorted([name, day.isoformat()] for name, day in data.real_moves),
    }
    arrays: dict[str, Any] = {"facts": np.array(json.dumps(facts))}
    if data.calendar is not None:
        arrays["calendar"] = data.calendar.to_numpy()
    for frame in _FRAMES:
        for column, values in getattr(data, frame).items():
            text = values.dtype == object
            arrays[f"{frame}.{column}"] = values.to_numpy(dtype=str if text else None)
    return arrays


def _market_data(arrays: Any) -> MarketData:
    facts = json.loads(str(arrays["facts"]))
    frames = {
        frame: pd.DataFrame(
            {n.partition(".")[2]: arrays[n] for n in arrays.files if n.startswith(f"{frame}.")}
        )
        for frame in _FRAMES
    }
    return MarketData(
        **frames,
        kind=DataKind(facts["kind"]),
        source=facts["source"],
        point_in_time_universe=facts["point_in_time_universe"],
        suspended=frozenset(facts["suspended"]),
        calendar=pd.DatetimeIndex(arrays["calendar"]) if "calendar" in arrays.files else None,
        real_moves=frozenset((name, date.fromisoformat(day)) for name, day in facts["real_moves"]),
    )
