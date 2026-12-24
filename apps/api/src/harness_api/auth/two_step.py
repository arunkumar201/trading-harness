"""Two-step sign-in with an authenticator app (TOTP, RFC 6238), and the recovery codes beside it."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import quote

import structlog
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr
from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.db import RecoveryCodeRow, UserRow
from harness_api.http import ApiError

ISSUER = "Trading harness"
RECOVERY_CODES = 10
log = structlog.get_logger("harness_api.auth")
_STEP = 30
_DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    start = digest[-1] & 15
    number = int.from_bytes(digest[start : start + 4], "big") & 0x7FFFFFFF
    return str(number % 10**_DIGITS).zfill(_DIGITS)


def step_of(secret: str, code: str, now: float | None = None) -> int | None:
    """The time step that this code belongs to: now, or one either way for a clock that is off."""
    current = int(time.time() if now is None else now) // _STEP
    found = None
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            found = step
    return found


def otpauth_uri(name: str, secret: str) -> str:
    label = quote(f"{ISSUER}:{name}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"


class Seal:
    """Encrypts the authenticator secrets, bound to their user, once ``TWO_STEP_SECRET`` is set.

    One that was saved before that stays readable. It is encrypted at the next setup.
    """

    def __init__(self, key: SecretStr | None, use: bytes = b"two-step:") -> None:
        """``use`` gives each kind of secret a key of its own."""
        given = key.get_secret_value().encode() if key else None
        self._cipher = AESGCM(hashlib.sha256(use + given).digest()) if given is not None else None

    def close(self, secret: str, user_id: str) -> str:
        if self._cipher is None:
            return f"plain:{secret}"
        nonce = os.urandom(12)
        sealed = self._cipher.encrypt(nonce, secret.encode(), user_id.encode())
        return "v1:" + base64.b64encode(nonce + sealed).decode()

    def open(self, kept: str, user_id: str) -> str:
        kind, _, value = kept.partition(":")
        if kind == "plain":
            return value
        try:
            if self._cipher is None:
                raise InvalidTag
            raw = base64.b64decode(value)
            return self._cipher.decrypt(raw[:12], raw[12:], user_id.encode()).decode()
        except (InvalidTag, binascii.Error) as error:
            log.error("two_step_key_wrong", setting="TWO_STEP_SECRET")
            raise ApiError(
                503,
                "unavailable",
                "Two-step sign-in can't be checked, because a key on the server was changed. "
                "Ask whoever runs this app.",
            ) from error


def _recovery_hash(user_id: str, code: str) -> str:
    # 80 random bits each, so a plain hash is enough.
    return hashlib.sha256(f"{user_id}:{code}".encode()).hexdigest()


def _tidy(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def is_app_code(code: str) -> bool:
    """By its form. A recovery code is longer and has letters."""
    return len(_tidy(code)) <= _DIGITS


async def new_recovery_codes(session: AsyncSession, user_id: str) -> list[str]:
    """Ten codes in place of the old ones. This is the only time that they can be read."""
    await session.execute(delete(RecoveryCodeRow).where(RecoveryCodeRow.user_id == user_id))
    codes = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    await session.execute(
        insert(RecoveryCodeRow),
        [{"user_id": user_id, "code_hash": _recovery_hash(user_id, code)} for code in codes],
    )
    return ["-".join(code[i : i + 4] for i in range(0, 16, 4)) for code in codes]


async def codes_left(session: AsyncSession, user_id: str) -> int:
    count = select(func.count()).select_from(RecoveryCodeRow)
    return await session.scalar(count.where(RecoveryCodeRow.user_id == user_id)) or 0


async def turn_off(session: AsyncSession, user_id: str) -> None:
    await session.execute(delete(RecoveryCodeRow).where(RecoveryCodeRow.user_id == user_id))
    nothing = {"totp_secret": None, "totp_enabled_at": None, "totp_last_step": None}
    await session.execute(update(UserRow).where(UserRow.id == user_id).values(nothing))


async def use_app_code(session: AsyncSession, user: UserRow, secret: str, code: str) -> bool:
    """Whether the code is right. It counts once: someone who saw it being typed can't repeat it."""
    step = step_of(secret, _tidy(code))
    if step is None:
        return False
    used = await session.scalar(
        update(UserRow)
        .where(
            UserRow.id == user.id,
            or_(UserRow.totp_last_step.is_(None), UserRow.totp_last_step < step),
        )
        .values(totp_last_step=step)
        .returning(UserRow.id)
    )
    return used is not None


async def use_recovery_code(session: AsyncSession, user_id: str, code: str) -> bool:
    tidy = _tidy(code)
    if len(tidy) != 16:
        return False
    used = await session.scalar(
        delete(RecoveryCodeRow)
        .where(
            RecoveryCodeRow.user_id == user_id,
            RecoveryCodeRow.code_hash == _recovery_hash(user_id, tidy),
        )
        .returning(RecoveryCodeRow.code_hash)
    )
    return used is not None


def enabled_now(user: UserRow) -> bool:
    return user.totp_enabled_at is not None and user.totp_secret is not None
