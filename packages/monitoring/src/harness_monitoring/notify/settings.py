"""Settings for the outside channels. Each stays off until it is switched on and complete."""

from __future__ import annotations

import base64
import re
from collections.abc import Mapping
from typing import Annotated, Any, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, ValidationError

PREFIX = "HARNESS_NOTIFY_"
SIGNING_KEY_PREFIX = "whsec_"

_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_ADDRESS = re.compile(r"[^\s@,;:<>()\"\\\x00-\x1f\x7f]+@[^\s@,;:<>()\"\\\x00-\x1f\x7f]+")


class SettingsError(ValueError):
    """A setting has a bad value. The message names the setting and never shows the value."""


def redact(text: str, *secrets: SecretStr | None) -> str:
    """Remove secrets and whole URLs, because some services put the key in the URL."""
    for secret in secrets:
        if secret is not None and secret.get_secret_value():
            text = text.replace(secret.get_secret_value(), "[redacted]")
    return _URL.sub("[url]", text)


def _check_address(value: str) -> str:
    if not _ADDRESS.fullmatch(value):
        raise ValueError("must be one plain address such as me@example.com")
    return value


def _check_webhook_url(value: SecretStr) -> SecretStr:
    url = value.get_secret_value()
    try:
        parts = urlsplit(url)
        # Reading the port also checks it. Printable ASCII only: the URL goes into a header.
        ok = bool(parts.hostname) and parts.port != 0 and re.fullmatch(r"https://[!-~]+", url)
    except ValueError:  # its text can quote the URL
        ok = False
    if not ok or "@" in parts.netloc:
        raise ValueError("must be an https:// address, without a user name or spaces")
    return value


def _check_signing_key(value: SecretStr) -> SecretStr:
    text = value.get_secret_value()
    try:
        key = base64.b64decode(text.removeprefix(SIGNING_KEY_PREFIX), validate=True)
    except ValueError:
        key = b""
    if not text.startswith(SIGNING_KEY_PREFIX) or len(key) < 24:
        raise ValueError(f"must be {SIGNING_KEY_PREFIX} and at least 24 random bytes in base64")
    return value


Address = Annotated[str, AfterValidator(_check_address)]
WebhookUrl = Annotated[SecretStr, AfterValidator(_check_webhook_url)]
"""Secret, because many services put a key in the address."""
SigningKey = Annotated[SecretStr, AfterValidator(_check_signing_key)]


class ChannelSettings(BaseModel):
    """A field that is still None is a setting that the channel can't work without."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    env_prefix: ClassVar[str]

    enabled: bool = False

    @classmethod
    def env_name(cls, field: str) -> str:
        return f"{PREFIX}{cls.env_prefix}_{field.upper()}"

    def missing(self) -> tuple[str, ...]:
        """Environment names that still need a value."""
        return tuple(
            self.env_name(field)
            for field in type(self).model_fields
            if getattr(self, field) is None
        )

    def disabled_reason(self) -> str | None:
        """Why the channel is off, for the UI. None when it is ready."""
        if not self.enabled:
            return "switched off"
        missing = self.missing()
        return f"missing {', '.join(missing)}" if missing else None


class TelegramSettings(ChannelSettings):
    env_prefix = "TELEGRAM"

    bot_token: SecretStr | None = None
    chat_id: str | None = None


class EmailSettings(ChannelSettings):
    env_prefix = "EMAIL"

    host: str | None = None
    port: int = Field(default=587, ge=1, le=65_535)
    """587 goes with ``starttls``; servers that use ``tls`` normally listen on 465."""
    security: Literal["starttls", "tls"] = "starttls"
    username: str | None = None
    password: SecretStr | None = None
    from_address: Address | None = None
    to_address: Address | None = None


class WebPushSettings(ChannelSettings):
    env_prefix = "WEBPUSH"

    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str | None = None


class WebhookSettings(ChannelSettings):
    env_prefix = "WEBHOOK"

    url: WebhookUrl | None = None
    signing_key: SigningKey | None = None


class NotifySettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    telegram: TelegramSettings = TelegramSettings()
    email: EmailSettings = EmailSettings()
    webpush: WebPushSettings = WebPushSettings()
    webhook: WebhookSettings = WebhookSettings()

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        """Read ``HARNESS_NOTIFY_*`` names. A blank value counts as not set."""
        values: dict[str, dict[str, str]] = {}
        for name, section in _SECTIONS.items():
            found = {f: env.get(section.env_name(f), "").strip() for f in section.model_fields}
            values[name] = {field: value for field, value in found.items() if value}
        problems: list[str] = []
        try:
            return cls.model_validate(values)
        except ValidationError as exc:
            problems = [
                _problem(e["loc"], e["msg"])
                for e in exc.errors(include_input=False, include_url=False, include_context=False)
            ]
        # Raised here, not in the handler: pydantic's error keeps the raw values.
        raise SettingsError("; ".join(problems))

    def describe_missing(self) -> dict[str, tuple[str, ...]]:
        """Environment names each channel still needs. An empty tuple means nothing is missing."""
        needs: dict[str, tuple[str, ...]] = {}
        for name in _SECTIONS:
            section: ChannelSettings = getattr(self, name)
            switch = () if section.enabled else (section.env_name("enabled"),)
            needs[name] = switch + section.missing()
        return needs


_SECTIONS: dict[str, type[ChannelSettings]] = {
    "telegram": TelegramSettings,
    "email": EmailSettings,
    "webpush": WebPushSettings,
    "webhook": WebhookSettings,
}


def _problem(loc: tuple[Any, ...], message: str) -> str:
    return f"{_SECTIONS[loc[0]].env_name(str(loc[1]))}: {message}"
