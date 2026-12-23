from __future__ import annotations

import traceback

import pytest

from harness_monitoring.notify.settings import NotifySettings, SettingsError, redact
from test_notify_support import PASSWORD, SIGNING_KEY, TOKEN, VAPID_KEY
from test_notify_support import no_network as no_network

ENV = {
    "HARNESS_NOTIFY_TELEGRAM_ENABLED": "true",
    "HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN": TOKEN,
    "HARNESS_NOTIFY_TELEGRAM_CHAT_ID": "42",
    "HARNESS_NOTIFY_EMAIL_ENABLED": "1",
    "HARNESS_NOTIFY_EMAIL_HOST": "smtp.example.com",
    "HARNESS_NOTIFY_EMAIL_USERNAME": "me",
    "HARNESS_NOTIFY_EMAIL_PASSWORD": PASSWORD,
    "HARNESS_NOTIFY_EMAIL_FROM_ADDRESS": "bot@example.com",
    "HARNESS_NOTIFY_EMAIL_TO_ADDRESS": "me@example.com",
    "HARNESS_NOTIFY_WEBPUSH_ENABLED": "yes",
    "HARNESS_NOTIFY_WEBPUSH_VAPID_PUBLIC_KEY": "public",
    "HARNESS_NOTIFY_WEBPUSH_VAPID_PRIVATE_KEY": VAPID_KEY,
    "HARNESS_NOTIFY_WEBPUSH_VAPID_SUBJECT": "mailto:me@example.com",
    "HARNESS_NOTIFY_WEBHOOK_ENABLED": "true",
    "HARNESS_NOTIFY_WEBHOOK_URL": "https://hooks.example.com:8443/in/SECRET-path?a=1",
    "HARNESS_NOTIFY_WEBHOOK_SIGNING_KEY": SIGNING_KEY,
    "UNRELATED": "x",
}


def test_everything_is_off_by_default() -> None:
    settings = NotifySettings.from_env({})
    assert settings.telegram.disabled_reason() == "switched off"
    assert settings.describe_missing() == {
        "telegram": (
            "HARNESS_NOTIFY_TELEGRAM_ENABLED",
            "HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN",
            "HARNESS_NOTIFY_TELEGRAM_CHAT_ID",
        ),
        "email": (
            "HARNESS_NOTIFY_EMAIL_ENABLED",
            "HARNESS_NOTIFY_EMAIL_HOST",
            "HARNESS_NOTIFY_EMAIL_USERNAME",
            "HARNESS_NOTIFY_EMAIL_PASSWORD",
            "HARNESS_NOTIFY_EMAIL_FROM_ADDRESS",
            "HARNESS_NOTIFY_EMAIL_TO_ADDRESS",
        ),
        "webpush": (
            "HARNESS_NOTIFY_WEBPUSH_ENABLED",
            "HARNESS_NOTIFY_WEBPUSH_VAPID_PUBLIC_KEY",
            "HARNESS_NOTIFY_WEBPUSH_VAPID_PRIVATE_KEY",
            "HARNESS_NOTIFY_WEBPUSH_VAPID_SUBJECT",
        ),
        "webhook": (
            "HARNESS_NOTIFY_WEBHOOK_ENABLED",
            "HARNESS_NOTIFY_WEBHOOK_URL",
            "HARNESS_NOTIFY_WEBHOOK_SIGNING_KEY",
        ),
    }


def test_complete_settings_are_ready() -> None:
    settings = NotifySettings.from_env(ENV)
    assert settings.describe_missing() == {
        "telegram": (),
        "email": (),
        "webpush": (),
        "webhook": (),
    }
    assert settings.telegram.disabled_reason() is None


def test_keys_alone_do_not_switch_a_channel_on() -> None:
    env = {k: v for k, v in ENV.items() if not k.endswith("_ENABLED")}
    assert NotifySettings.from_env(env).email.disabled_reason() == "switched off"


def test_a_blank_value_counts_as_missing() -> None:
    settings = NotifySettings.from_env(ENV | {"HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN": "  "})
    assert settings.telegram.disabled_reason() == "missing HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN"


def test_secrets_do_not_show() -> None:
    settings = NotifySettings.from_env(ENV)
    assert "SECRET" not in repr(settings) + str(settings) + settings.model_dump_json()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMAIL_PORT", "SECRET"),
        ("EMAIL_PORT", "0"),
        ("EMAIL_SECURITY", "SECRET"),
        ("TELEGRAM_ENABLED", "SECRET"),
        ("EMAIL_TO_ADDRESS", "a@b.com\nBcc: SECRET@x.com"),
        ("EMAIL_TO_ADDRESS", "a@b.com, SECRET@x.com"),
        ("EMAIL_FROM_ADDRESS", "SECRET"),
        ("WEBHOOK_URL", "http://example.com/SECRET"),
        ("WEBHOOK_URL", "https://"),
        ("WEBHOOK_URL", "https://:443/SECRET"),
        ("WEBHOOK_URL", "https://me:SECRET@example.com/"),
        ("WEBHOOK_URL", "https://example.com:SECRET/"),
        ("WEBHOOK_URL", "https://example.com/a\r\nX-SECRET: 1"),
        ("WEBHOOK_URL", "https://[SECRET/"),
        ("WEBHOOK_SIGNING_KEY", "SECRET"),
        ("WEBHOOK_SIGNING_KEY", "whsec_SECRET"),
        ("WEBHOOK_SIGNING_KEY", "whsec_not base64 SECRET SECRET SECRET SECRET"),
    ],
)
def test_a_bad_value_is_named_but_not_shown(name: str, value: str) -> None:
    with pytest.raises(SettingsError) as caught:
        NotifySettings.from_env(ENV | {f"HARNESS_NOTIFY_{name}": value})
    assert f"HARNESS_NOTIFY_{name}" in str(caught.value)
    shown = "".join(traceback.format_exception_only(caught.value))
    assert "SECRET" not in shown
    assert caught.value.__context__ is None


def test_redact_removes_secrets_and_urls() -> None:
    token = NotifySettings.from_env(ENV).telegram.bot_token
    text = redact(f"bad {TOKEN} at https://push.example/SECRET-endpoint now", token, None)
    assert text == "bad [redacted] at [url] now"
