"""Storage for trained models: one immutable directory per model, checked by hash on every read.

Artifacts are opaque bytes here. This package never uses pickle, because loading a pickle runs
whatever code is inside it.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Protocol

from pydantic import ValidationError

from harness_prediction.types import DataKind, ModelCard, ModelStatus, Record

MODEL_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
CARD_FILE: Final = "card.json"
MANIFEST_FILE: Final = "manifest.json"

_NAME = re.compile(MODEL_ID_PATTERN[1:-1])
_logger = logging.getLogger(__name__)

# The method named `list` hides the builtin inside the classes below.
type ModelCards = list[ModelCard]


class RegistryError(Exception):
    """Base class for registry failures."""


class InvalidNameError(RegistryError, ValueError):
    """A model id or artifact name is not safe to use as a file name."""


class ModelNotFoundError(RegistryError, LookupError):
    """No model is saved under this id."""


class ModelExistsError(RegistryError):
    """The id is taken by a model with different content."""


class ModelIntegrityError(RegistryError):
    """Saved files are missing, unreadable or do not match their recorded hashes."""


class ModelRegistry(Protocol):
    """Where trained models are kept."""

    def save(self, card: ModelCard, artifacts: Mapping[str, bytes]) -> None:
        """Save a model once. Saving identical content again is a no-op."""
        ...

    def card(self, model_id: str) -> ModelCard:
        """Return a model's card without reading its artifacts."""
        ...

    def load(self, model_id: str) -> tuple[ModelCard, dict[str, bytes]]:
        """Return the card and all artifacts, after checking every hash."""
        ...

    def list(
        self,
        horizon: int | None = None,
        status: ModelStatus | None = None,
        data_kind: DataKind | None = None,
    ) -> ModelCards:
        """Return matching cards, newest first."""
        ...


class _FileEntry(Record):
    sha256: str
    size: int


class _Manifest(Record):
    manifest_version: int = 1
    model_id: str
    files: dict[str, _FileEntry]


class FileModelRegistry:
    """Models as directories under ``root``.

    The hashes catch damaged and carelessly edited files. They are not signatures: someone who can
    write to ``root`` can also rewrite the manifest, so protect the directory itself.
    """

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def save(self, card: ModelCard, artifacts: Mapping[str, bytes]) -> None:
        """Save a model once. Saving identical content again is a no-op.

        Raises ModelExistsError if the id holds different content, and ValueError if the card
        contains NaN or infinity, which JSON cannot represent.
        """
        target = self._directory(card.model_id)
        files = {CARD_FILE: _card_bytes(card), **_checked_artifacts(artifacts)}
        manifest = _Manifest(
            model_id=card.model_id,
            files={
                name: _FileEntry(sha256=_sha256(content), size=len(content))
                for name, content in sorted(files.items())
            },
        )
        if target.exists():
            self._require_same(manifest)
            return

        self._root.mkdir(parents=True, exist_ok=True)
        staging = self._root / f".tmp-{uuid.uuid4().hex}"
        staging.mkdir()
        try:
            for name, content in files.items():
                _write_durably(staging / name, content)
            _write_durably(staging / MANIFEST_FILE, _json_bytes(manifest.model_dump(mode="json")))
            _sync_directory(staging)
            try:
                staging.rename(target)
            except OSError as error:
                if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
                self._require_same(manifest)
            else:
                _sync_directory(self._root)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def card(self, model_id: str) -> ModelCard:
        """Return a model's card without reading its artifacts."""
        return self._read_card(self._read_manifest(model_id))

    def load(self, model_id: str) -> tuple[ModelCard, dict[str, bytes]]:
        """Return the card and all artifacts, after checking every hash.

        Files that are not in the manifest are ignored and never returned.
        """
        manifest = self._read_manifest(model_id)
        card = self._read_card(manifest)
        artifacts = {
            name: self._read_file(manifest, name) for name in manifest.files if name != CARD_FILE
        }
        return card, artifacts

    def digest(self, model_id: str) -> str:
        """One hash over the card and all artifacts, after checking each of them."""
        self.load(model_id)
        manifest = self._read_manifest(model_id)
        return _sha256(_json_bytes(manifest.model_dump(mode="json")))

    def list(
        self,
        horizon: int | None = None,
        status: ModelStatus | None = None,
        data_kind: DataKind | None = None,
    ) -> ModelCards:
        """Return matching cards, newest first. Damaged models are logged and left out."""
        if not self._root.is_dir():
            return []
        cards = []
        for entry in self._root.iterdir():
            if not _NAME.fullmatch(entry.name) or not entry.is_dir():
                continue
            try:
                card = self.card(entry.name)
            except RegistryError:
                _logger.exception("leaving damaged model %s out of the list", entry.name)
                continue
            if (
                (horizon is None or card.spec.horizon == horizon)
                and (status is None or card.status is status)
                and (data_kind is None or card.data_kind is data_kind)
            ):
                cards.append(card)
        return sorted(cards, key=lambda card: (card.created_at, card.model_id), reverse=True)

    def _directory(self, model_id: str) -> Path:
        if not _NAME.fullmatch(model_id):
            raise InvalidNameError(f"invalid model id: {model_id[:140]!r}")
        return self._root / model_id

    def _require_same(self, manifest: _Manifest) -> None:
        self.load(manifest.model_id)
        if self._read_manifest(manifest.model_id) != manifest:
            raise ModelExistsError(
                f"model {manifest.model_id} is already saved with different content"
            )

    def _read_manifest(self, model_id: str) -> _Manifest:
        directory = self._directory(model_id)
        if not directory.is_dir():
            raise ModelNotFoundError(f"no model named {model_id}")
        try:
            manifest = _Manifest.model_validate_json((directory / MANIFEST_FILE).read_bytes())
        except (OSError, ValidationError) as error:
            raise ModelIntegrityError(f"model {model_id}: unreadable manifest") from error
        if (
            manifest.model_id != model_id
            or CARD_FILE not in manifest.files
            or not all(_NAME.fullmatch(name) for name in manifest.files)
        ):
            raise ModelIntegrityError(f"model {model_id}: invalid manifest")
        return manifest

    def _read_card(self, manifest: _Manifest) -> ModelCard:
        try:
            card = ModelCard.model_validate_json(self._read_file(manifest, CARD_FILE))
        except ValidationError as error:
            raise ModelIntegrityError(f"model {manifest.model_id}: invalid card") from error
        if card.model_id != manifest.model_id:
            raise ModelIntegrityError(f"model {manifest.model_id}: card is for another model")
        return card

    def _read_file(self, manifest: _Manifest, name: str) -> bytes:
        try:
            content = (self._directory(manifest.model_id) / name).read_bytes()
        except OSError as error:
            raise ModelIntegrityError(f"model {manifest.model_id}: cannot read {name}") from error
        if _sha256(content) != manifest.files[name].sha256:
            raise ModelIntegrityError(f"model {manifest.model_id}: {name} does not match its hash")
        return content


def validate_artifact_name(name: str) -> str:
    """Return the name if it is a plain, unreserved file name; raise InvalidNameError if not."""
    if not _NAME.fullmatch(name):
        raise InvalidNameError(f"invalid artifact name: {name[:140]!r}")
    if name.lower() in (CARD_FILE, MANIFEST_FILE):
        raise InvalidNameError(f"artifact name {name!r} is reserved")
    return name


def _checked_artifacts(artifacts: Mapping[str, bytes]) -> dict[str, bytes]:
    # Names that differ only in case would overwrite each other on macOS and Windows.
    if len({name.lower() for name in artifacts}) != len(artifacts):
        raise InvalidNameError("artifact names must differ by more than upper and lower case")
    return {validate_artifact_name(name): content for name, content in artifacts.items()}


def _card_bytes(card: ModelCard) -> bytes:
    try:
        # Pydantic writes NaN as null without a word, so look for it before converting.
        json.dumps(card.model_dump(), default=str, allow_nan=False)
        return _json_bytes(card.model_dump(mode="json"))
    except ValueError as error:
        raise ValueError(f"model card {card.model_id} is not plain JSON: {error}") from error


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, indent=2, allow_nan=False).encode()


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _write_durably(path: Path, content: bytes) -> None:
    with path.open("xb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())


def _sync_directory(path: Path) -> None:
    """Make renames and new names in a directory survive a crash. Windows has no such call."""
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
