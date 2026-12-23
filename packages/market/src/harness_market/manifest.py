"""Which Parquet files make up each version of a dataset.

A dataset is one folder. Its data files and manifests are never changed once written:

    CURRENT                     the newest version
    manifests/<version>.json    named by the hash of its own bytes
    ...                         data files, each listed in a manifest with its hash

A write saves its data files, then a manifest, then points ``CURRENT`` at it. A crash on the way
leaves files that no version lists, and the last version as it was.

A manifest holds the whole list of files, or, for a long list, only what changed since its
``parent``. The hash covers the parent's name, so it still fixes every file of the version.
``published_at`` says when the version was made. Manifests from before that field don't have it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from harness.domain import as_utc

if sys.platform != "win32":
    import fcntl

_VERSION = re.compile(r"[0-9a-f]{64}")
_LONG = 64
"""Lists up to this length are always written whole, and a longer one at least this often."""


class UnknownVersion(ValueError):
    """No such version was ever published here."""


class DamagedStore(OSError):
    """A stored file is missing or is not what was written."""


@dataclass(frozen=True, slots=True)
class DataFile:
    path: str
    """Inside the dataset's folder."""
    period: str
    """The year (``2026``) or the IST day (``2026-12-21``) whose bars it holds."""
    sha256: str


class Manifests:
    def __init__(self, folder: Path, dataset: str) -> None:
        self.folder = folder
        self.dataset = dataset
        self._current = folder / "CURRENT"
        self._folder = folder / "manifests"
        # The last list worked out, and how many manifests ago the list was written whole.
        self._last: tuple[str, tuple[DataFile, ...], int] | None = None

    def newest(self) -> str:
        try:
            version = self._current.read_text()
        except FileNotFoundError:
            first = _hash(self._first())
            if all(p.stem == first for p in self._folder.glob("*.json")):
                return first
            if self._current.exists():  # another process has just written it
                return self.newest()
            raise DamagedStore(f"{self._current} is missing.") from None
        if not _VERSION.fullmatch(version):
            raise DamagedStore(f"{self._current} is damaged.")
        return version

    def files(self, version: str) -> tuple[DataFile, ...]:
        """In the order they were added."""
        known = _VERSION.fullmatch(version) and (
            self._path(version).exists() or version == _hash(self._first())
        )
        if not known:
            raise UnknownVersion(f"There is no version {version!r} of {self.dataset}.")
        return self._resolve(version)[0]

    @contextmanager
    def writing(self) -> Iterator[None]:
        """One writer at a time, also across processes (not on Windows)."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / ".lock").open("w") as lock:
            if sys.platform != "win32":
                fcntl.flock(lock, fcntl.LOCK_EX)
            version = self.newest()
            if not self._current.exists():
                _save(self._path(version), self._first())
                self._point_to(version)
            yield

    def add(self, folder: str, period: str, data: bytes) -> DataFile:
        """Save a data file. It belongs to no version until it is published."""
        sha256 = _hash(data)
        file = DataFile(f"{folder}/{sha256}.parquet", period, sha256)
        _save(self.folder / file.path, data)
        return file

    def publish(self, added: Sequence[DataFile], removed: Sequence[DataFile], at: datetime) -> str:
        """Make a new version. ``removed`` files leave the list and stay on disk."""
        parent = self.newest()
        old, steps = self._resolve(parent)
        files, steps = _change(old, added, removed), steps + 1
        content: dict[str, Any] = {
            "dataset": self.dataset,
            "parent": parent,
            "published_at": as_utc(at).isoformat(),
        }
        if len(files) <= _LONG or steps >= _LONG:
            content["files"], steps = [asdict(f) for f in files], 0
        else:
            content["added"] = [asdict(f) for f in added]
            content["removed"] = [asdict(f) for f in removed]
        data = _encode(content)
        version = _hash(data)
        _save(self._path(version), data)
        self._point_to(version)
        self._last = (version, files, steps)
        return version

    def versions(self) -> list[tuple[str, datetime | None]]:
        """Every version up to the newest, oldest first, and when each was published."""
        found = []
        version: str | None = self.newest()
        while version is not None:
            content = self._load(version)
            at = content.get("published_at")
            found.append((version, None if at is None else datetime.fromisoformat(at)))
            version = content["parent"]
        return found[::-1]

    def read_checked(self, file: DataFile) -> bytes:
        try:
            data = (self.folder / file.path).read_bytes()
        except FileNotFoundError:
            raise DamagedStore(f"{self.folder / file.path} is missing.") from None
        if _hash(data) != file.sha256:
            raise DamagedStore(f"{self.folder / file.path} has changed since it was written.")
        return data

    def verify(self) -> int:
        """Check every version ever published. Returns how many data files were checked."""
        versions = {self.newest()} | {p.stem for p in self._folder.glob("*.json")}
        files: set[DataFile] = set()
        problems = []
        for version in sorted(versions):
            try:
                content = self._load(version)
            except DamagedStore as problem:
                problems.append(str(problem))
                continue
            files.update(DataFile(**f) for f in content.get("files") or content.get("added", []))
            parent = content["parent"]
            if parent is not None and parent not in versions:
                problems.append(f"{self._path(parent)} is missing.")
        for file in sorted(files, key=lambda f: f.path):
            try:
                self.read_checked(file)
            except DamagedStore as problem:
                problems.append(str(problem))
        if problems:
            raise DamagedStore("\n".join(problems))
        return len(files)

    def _path(self, version: str) -> Path:
        return self._folder / f"{version}.json"

    def _point_to(self, version: str) -> None:
        _save(self._current, version.encode())

    def _first(self) -> bytes:
        """The version before the first write: empty, or the files of the layout that had no
        manifests (``1d/2026.parquet`` and ``1m/2026-12-21/*.parquet``)."""
        files = []
        for path in sorted([*self.folder.glob("*.parquet"), *self.folder.glob("*-*-*/*.parquet")]):
            period = path.stem if path.parent == self.folder else path.parent.name
            name = path.relative_to(self.folder).as_posix()
            files.append(asdict(DataFile(name, period, _hash(path.read_bytes()))))
        return _encode({"dataset": self.dataset, "parent": None, "files": files})

    def _load(self, version: str) -> dict[str, Any]:
        path = self._path(version)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            data = self._first()  # not on disk until the first write
            if _hash(data) != version:
                raise DamagedStore(f"{path} is missing.") from None
        if _hash(data) != version:
            raise DamagedStore(f"{path} has changed since it was written.")
        content: dict[str, Any] = json.loads(data)
        return content

    def _resolve(self, version: str) -> tuple[tuple[DataFile, ...], int]:
        last, changes, at = self._last, [], version
        while True:
            if last is not None and last[0] == at:
                files, steps = last[1], last[2]
                break
            content = self._load(at)
            if "files" in content:
                files, steps = _files(content["files"]), 0
                break
            changes.append(content)
            at = content["parent"]
        for change in reversed(changes):
            files = _change(files, _files(change["added"]), _files(change["removed"]))
        self._last = (version, files, steps + len(changes))
        return files, steps + len(changes)


def _change(
    files: tuple[DataFile, ...], added: Sequence[DataFile], removed: Sequence[DataFile]
) -> tuple[DataFile, ...]:
    gone = set(removed)
    return (*(f for f in files if f not in gone), *added)


def _files(rows: list[dict[str, str]]) -> tuple[DataFile, ...]:
    return tuple(DataFile(**row) for row in rows)


def _encode(content: dict[str, Any]) -> bytes:
    return json.dumps(content, sort_keys=True, separators=(",", ":")).encode()


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save(path: Path, data: bytes) -> None:
    """All of it or nothing, also when the machine loses power."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    if sys.platform != "win32":
        folder = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
