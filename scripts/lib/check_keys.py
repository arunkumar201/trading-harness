"""The calls behind scripts/check-keys.sh: one per key, only reading, with the standard library.

Only a word and names of settings are printed. Never an address, an answer or the text of an error:
each of those can hold a key.
"""

from __future__ import annotations

import base64
import contextlib
import os
import smtplib
import ssl
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

SECONDS = 10.0
GEMINI = "https://generativelanguage.googleapis.com"
TELEGRAM = "https://api.telegram.org"
FINNHUB = "https://finnhub.io"
FRED = "https://api.stlouisfed.org"
EIA = "https://api.eia.gov"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key to another address."""

    def redirect_request(self, *args: Any) -> None:
        return None


def ask(
    url: str,
    expect: bytes,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    refused: tuple[int, ...] = (401, 403),
) -> str:
    """``expect`` is part of a good answer, so that some other page with a 200 is not one."""
    if not url.startswith(("http://", "https://")):
        return "unreachable"
    request = urllib.request.Request(  # noqa: S310 - http and https only, see above
        url, data=data, headers={"User-Agent": "trading-harness/0.1", **(headers or {})}
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=SECONDS) as reply:
            return "ok" if expect in reply.read(65_536) else "unreachable"
    except urllib.error.HTTPError as error:
        error.close()
        return "refused" if error.code in refused else "unreachable"


def sign_in(host: str, port: str, security: str, user: str, password: str) -> str:
    """Signs in to the mail server and leaves. No message is sent."""
    context = ssl.create_default_context()
    client: smtplib.SMTP
    if security == "tls":
        client = smtplib.SMTP_SSL(host, int(port), timeout=SECONDS, context=context)
    else:
        client = smtplib.SMTP(host, int(port), timeout=SECONDS)
    try:
        with client:
            if security != "tls":
                client.starttls(context=context)  # raises before the password goes in the clear
            client.login(user, password)
    except smtplib.SMTPAuthenticationError:
        return "refused"
    return "ok"


def _basic(user: str, password: str) -> dict[str, str]:
    if not user or not password:
        return {}
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def _from_here(url: str, port: str) -> str:
    """scripts/worldmonitor.sh writes the name that only Docker knows. It is published here."""
    parts = urlsplit(url)
    if parts.hostname != "worldmonitor":
        return url
    return parts._replace(netloc=f"127.0.0.1:{port}").geturl()


Service = tuple[str, tuple[str, ...], Callable[[], str]]


def services(env: dict[str, str]) -> list[Service]:
    """Each with the settings it can't be asked without, and the call."""

    def get(name: str, default: str = "") -> str:
        return env.get(name) or default

    def mail(prefix: str) -> Service:
        label = "sign-in e-mail server" if prefix == "SMTP" else "alert e-mail server"
        return (
            label,
            (f"{prefix}_HOST", f"{prefix}_USERNAME", f"{prefix}_PASSWORD"),
            lambda: sign_in(
                get(f"{prefix}_HOST"),
                get(f"{prefix}_PORT", "587"),
                get(f"{prefix}_SECURITY", "starttls"),
                get(f"{prefix}_USERNAME"),
                get(f"{prefix}_PASSWORD"),
            ),
        )

    def telegram() -> str:
        token = quote(get("HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN"), safe=":")
        chat = urlencode({"chat_id": get("HARNESS_NOTIFY_TELEGRAM_CHAT_ID")})
        url = f"{TELEGRAM}/bot{token}/getChat?{chat}"
        return ask(url, b'"ok":true', refused=(400, 401, 403, 404))

    def worldmonitor() -> str:
        url = _from_here(get("WORLDMONITOR_URL").rstrip("/"), get("WM_PORT", "3000"))
        return ask(
            f"{url}/api/mcp",
            b'"tools"',
            headers={
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
                "X-WorldMonitor-Key": get("WORLDMONITOR_API_KEY"),
            },
            data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
        )

    def fred() -> str:
        query = urlencode(
            {"series_id": "DGS10", "file_type": "json", "api_key": get("FRED_API_KEY")}
        )
        return ask(f"{FRED}/fred/series?{query}", b'"seriess"', refused=(400, 401, 403))

    def llm() -> str:
        url = get("LLM_API_URL")
        if not url.endswith("/chat/completions"):
            return "not checked"
        return ask(
            url.removesuffix("/chat/completions") + "/models",
            b'"data"',
            headers={"Authorization": f"Bearer {get('LLM_API_KEY')}"},
            refused=(400, 401, 403),
        )

    def openbb() -> str:
        # A series, not the list of sources: only a data route surely asks for the password.
        since = (date.today() - timedelta(days=30)).isoformat()
        query = urlencode({"symbol": "DGS10", "provider": "fred", "start_date": since})
        return ask(
            f"{get('OPENBB_URL').rstrip('/')}/api/v1/economy/fred_series?{query}",
            b"",  # it says "no data" without a body
            headers=_basic(get("OPENBB_USERNAME"), get("OPENBB_PASSWORD")),
        )

    return [
        (
            "AI model",
            ("GEMINI_API_KEY",),
            lambda: ask(
                f"{GEMINI}/v1beta/models?pageSize=1",
                b'"models"',
                headers={"x-goog-api-key": get("GEMINI_API_KEY")},
                refused=(400, 401, 403),  # Google answers 400 to a wrong key
            ),
        ),
        mail("SMTP"),
        mail("HARNESS_NOTIFY_EMAIL"),
        (
            "Telegram bot",
            ("HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN", "HARNESS_NOTIFY_TELEGRAM_CHAT_ID"),
            telegram,
        ),
        ("alert webhook", ("HARNESS_NOTIFY_WEBHOOK_URL",), lambda: "not checked"),
        ("live prices", (), lambda: "not chosen"),
        ("WorldMonitor", ("WORLDMONITOR_URL", "WORLDMONITOR_API_KEY"), worldmonitor),
        (
            "Finnhub",
            ("FINNHUB_API_KEY",),
            lambda: ask(
                f"{FINNHUB}/api/v1/quote?symbol=AAPL",
                b'"c"',
                headers={"X-Finnhub-Token": get("FINNHUB_API_KEY")},
            ),
        ),
        ("FRED", ("FRED_API_KEY",), fred),
        (
            "EIA",
            ("EIA_API_KEY",),
            lambda: ask(f"{EIA}/v2/?{urlencode({'api_key': get('EIA_API_KEY')})}", b'"response"'),
        ),
        ("WorldMonitor's AI model", ("LLM_API_URL", "LLM_API_KEY"), llm),
        ("OpenBB", ("OPENBB_URL",), openbb),
        (
            "MLflow",
            ("MLFLOW_TRACKING_URI",),
            lambda: ask(
                f"{get('MLFLOW_TRACKING_URI').rstrip('/')}"
                "/api/2.0/mlflow/experiments/search?max_results=1",
                b'"experiments"',
                headers=_basic(get("MLFLOW_TRACKING_USERNAME"), get("MLFLOW_TRACKING_PASSWORD")),
            ),
        ),
    ]


NOTES = {
    "not chosen": "no price provider is chosen yet (issue #107)",
    "not checked": "no call that only reads can try it",
}


def bounded(call: Callable[[], str]) -> str:
    """A time limit for the whole call, a slow name lookup included."""
    answer = ["unreachable"]

    def run() -> None:
        # The text of an error can hold the key or the address, so it goes nowhere.
        with contextlib.suppress(Exception):
            answer[0] = call()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(SECONDS)
    return answer[0]


def read_env(path: str) -> dict[str, str]:
    """The values of .env, without running it as code. The shell wins, as it does for Compose."""
    values = {}
    with (
        contextlib.suppress(FileNotFoundError),
        open(path, encoding="utf-8", errors="replace") as file,
    ):
        for line in file:
            name, found, value = line.partition("=")
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if found and not name.startswith("#"):
                values[name] = value
    values.update((name, value) for name, value in os.environ.items() if value)
    return values


def main(env_file: str) -> int:
    env = read_env(env_file)
    failed = False
    for label, needed, call in services(env):
        missing = [name for name in needed if not env.get(name)]
        word = "missing" if missing else bounded(call)
        note = ", ".join(missing) or NOTES.get(word, "")
        print(f"{word:<13}{label}{': ' if note else ''}{note}", flush=True)
        failed = failed or word in ("refused", "unreachable")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
