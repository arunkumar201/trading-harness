"""Tests scripts/check-keys.sh with fake servers on this computer: no key and no internet needed.

Each test runs a copy of the script with an .env of its own.

    python3 scripts/tests/test_check_keys.py
"""

from __future__ import annotations

import base64
import os
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
WORDS = ("ok", "missing", "refused", "unreachable", "not checked", "not chosen")

# Every secret is made of capitals that the script never prints, so that any part of one stands out.
KEYS = {
    "GEMINI_API_KEY": "QZXJGEMINIQZXJ",
    "SMTP_PASSWORD": "QZXJSMTPQZXJ",
    "HARNESS_NOTIFY_EMAIL_PASSWORD": "QZXJALERTMAILQZXJ",
    "HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN": "123456:QZXJTELEGRAMQZXJ",
    "HARNESS_NOTIFY_WEBHOOK_URL": "https://hooks.invalid/QZXJHOOKQZXJ",
    "WORLDMONITOR_API_KEY": "QZXJWORLDQZXJ",
    "FINNHUB_API_KEY": "QZXJFINNHUBQZXJ",
    "FRED_API_KEY": "QZXJFREDQZXJ",
    "EIA_API_KEY": "QZXJENERGYQZXJ",
    "LLM_API_KEY": "QZXJLLMQZXJ",
    "OPENBB_PASSWORD": "QZXJOPENBBQZXJ",
    "MLFLOW_TRACKING_PASSWORD": "QZXJMLFLOWQZXJ",
}

# Path without the query, or its start: what a good answer looks like.
ANSWERS = {
    "/v1beta/models": b'{"models": []}',
    "/bot123456:QZXJTELEGRAMQZXJ/getChat": b'{"ok":true,"result":{}}',
    "/api/mcp": b'{"jsonrpc":"2.0","id":1,"result":{"tools":[]}}',
    "/api/v1/quote": b'{"c": 1}',
    "/fred/series": b'{"seriess": []}',
    "/v2/": b'{"response": {}}',
    "/openai/models": b'{"data": []}',
    "/api/v1/economy/fred_series": b'{"results": []}',
    "/api/2.0/mlflow/experiments/search": b'{"experiments": []}',
}


class FakeWeb(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.mode = "ok"
        self.status = 401
        self.calls: list[tuple[str, str, dict[str, str], bytes]] = []
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def handle_error(self, request: object, client_address: object) -> None:
        """The script hangs up on a slow answer, which is no error here."""


class _Handler(BaseHTTPRequestHandler):
    server: FakeWeb

    def do_GET(self) -> None:
        self._answer()

    def do_POST(self) -> None:
        self._answer()

    def _answer(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        self.server.calls.append((self.command, self.path, dict(self.headers), body))
        # What a careless service might say back: the address and the headers, so every key.
        echo = f"{unquote(self.path)} {dict(self.headers)}"
        mode = self.server.mode
        if mode == "hang":
            time.sleep(3)
        if mode == "redirect":
            self.send_response(302)
            self.send_header("Location", f"/elsewhere?{echo.split(' ')[0]}")
            self.end_headers()
        elif mode == "refuse":
            self.send_response(self.server.status, echo)
            self.end_headers()
            self.wfile.write(echo.encode())
        elif mode == "garbage":
            self.wfile.write(f"{echo}\r\n\r\n".encode())  # not HTTP at all
        else:
            path = urlsplit(self.path).path
            found = ANSWERS.get(path)
            self.send_response(200 if found else 404)
            self.end_headers()
            self.wfile.write((found or echo.encode()) if mode == "ok" else echo.encode())

    def log_message(self, format: str, *args: object) -> None:
        pass


class FakeMail(socketserver.ThreadingTCPServer):
    """Just enough SMTP for a sign-in. ``implicit`` is TLS from the first byte, else STARTTLS."""

    daemon_threads = True

    def __init__(self, certificate: str, implicit: bool) -> None:
        super().__init__(("127.0.0.1", 0), _Mail)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(certificate)
        self.implicit = implicit
        self.accept = True
        self.commands: list[str] = []

    def handle_error(self, request: object, client_address: object) -> None:
        pass


class _Mail(socketserver.BaseRequestHandler):
    server: FakeMail

    def handle(self) -> None:
        connection = self.request
        if self.server.implicit:
            connection = self.server.tls.wrap_socket(connection, server_side=True)
        with connection:
            self.talk(connection)

    def talk(self, connection: socket.socket, greet: bool = True) -> None:
        lines = connection.makefile("rb")
        if greet:
            connection.sendall(b"220 fake\r\n")
        while line := lines.readline().decode().strip():
            verb = line.split(" ")[0].upper()
            self.server.commands.append(verb)
            if verb == "EHLO":
                connection.sendall(b"250-fake\r\n250-STARTTLS\r\n250 AUTH PLAIN\r\n")
            elif verb == "STARTTLS":
                connection.sendall(b"220 go\r\n")
                with self.server.tls.wrap_socket(connection, server_side=True) as secured:
                    self.talk(secured, greet=False)
                return
            elif verb == "AUTH":
                said = base64.b64decode(line.split(" ")[-1]).replace(b"\0", b" ")
                code = b"235 ok " if self.server.accept else b"535 no "
                connection.sendall(code + said + b"\r\n")
            elif verb == "QUIT":
                connection.sendall(b"221 bye\r\n")
                return
            else:
                connection.sendall(b"250 ok\r\n")


def serve(server: socketserver.BaseServer) -> None:
    threading.Thread(target=server.serve_forever, daemon=True).start()


def closed_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


class CheckKeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.folder = Path(tempfile.mkdtemp())
        cls.repo = cls.folder / "repo"
        (cls.repo / "scripts/lib").mkdir(parents=True)
        for name in ("check-keys.sh", "lib/common.sh", "lib/check_keys.py"):
            shutil.copy(ROOT / "scripts" / name, cls.repo / "scripts" / name)
        cls.certificate = str(cls.folder / "certificate.pem")
        subprocess.run(  # noqa: S603 - a fixed command
            [  # noqa: S607
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                "-addext", "keyUsage=critical,digitalSignature,keyCertSign",
                "-keyout", cls.certificate, "-out", cls.certificate,
            ],
            check=True,
            capture_output=True,
        )  # fmt: skip

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.folder)

    def setUp(self) -> None:
        self.web = FakeWeb()
        self.sign_in_mail = FakeMail(self.certificate, implicit=False)
        self.alert_mail = FakeMail(self.certificate, implicit=True)
        for server in (self.web, self.sign_in_mail, self.alert_mail):
            serve(server)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def settings(self, web: str, mail: tuple[int, int]) -> dict[str, str]:
        return {
            **KEYS,
            "SMTP_HOST": "127.0.0.1",
            "SMTP_PORT": str(mail[0]),
            "SMTP_USERNAME": "owner",
            "HARNESS_NOTIFY_EMAIL_HOST": "127.0.0.1",
            "HARNESS_NOTIFY_EMAIL_PORT": str(mail[1]),
            "HARNESS_NOTIFY_EMAIL_SECURITY": "tls",
            "HARNESS_NOTIFY_EMAIL_USERNAME": "owner",
            "HARNESS_NOTIFY_TELEGRAM_CHAT_ID": "42",
            "WORLDMONITOR_URL": web,
            "LLM_API_URL": f"{web}/openai/chat/completions",
            "OPENBB_URL": web,
            "OPENBB_USERNAME": "harness",
            "MLFLOW_TRACKING_URI": web,
            "MLFLOW_TRACKING_USERNAME": "harness",
        }

    def run_check(
        self,
        values: dict[str, str],
        *,
        hosts: str | None = None,
        seconds: float = 5,
        trusted: bool = True,
    ) -> tuple[int, dict[str, str], str]:
        """With ``hosts``, the services with a fixed address are at that one instead."""
        lines = "".join(f"{name}={value}\n" for name, value in values.items())
        (self.repo / ".env").write_text(f"# a comment\n{lines}")
        command = ["bash", str(self.repo / "scripts/check-keys.sh")]
        if hosts is not None:
            command = [
                sys.executable,
                "-c",
                "import ssl, sys, check_keys as c\n"
                "if sys.argv[4]:\n"
                "    make = ssl.create_default_context\n"
                "    ssl.create_default_context = lambda: make(cafile=sys.argv[4])\n"
                "c.GEMINI = c.TELEGRAM = c.FINNHUB = c.FRED = c.EIA = sys.argv[2]\n"
                "c.SECONDS = float(sys.argv[3])\n"
                "sys.exit(c.main(sys.argv[1]))",
                str(self.repo / ".env"),
                hosts,
                str(seconds),
                self.certificate if trusted else "",
            ]
        # Nothing of this computer's own settings: no key, no proxy.
        env = {
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(self.repo / "scripts/lib"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "no_proxy": "*",
        }
        run = subprocess.run(  # noqa: S603 - our own script
            command, env=env, capture_output=True, text=True, timeout=60
        )
        output = run.stdout + run.stderr
        self.assertNotIn("QZXJ", output)
        self.assertNotIn("Traceback", output)
        found = {}
        for line in run.stdout.splitlines():
            word = next((word for word in WORDS if line.startswith(f"{word} ")), None)
            self.assertIsNotNone(word, line)
            assert word is not None
            found[line[len(word) :].strip().split(":")[0]] = word
        return run.returncode, found, output

    def words(self, found: dict[str, str]) -> set[str]:
        """What the services that can be checked said."""
        return {word for word in found.values() if word not in ("not checked", "not chosen")}

    def test_an_empty_env_file_passes(self) -> None:
        for values in ({}, dict.fromkeys(KEYS, "")):
            code, found, output = self.run_check(values)

            self.assertEqual(code, 0, output)
            self.assertEqual(found.pop("live prices"), "not chosen")
            self.assertEqual(set(found.values()), {"missing"}, output)
        (self.repo / ".env").unlink()
        code = subprocess.run(  # noqa: S603 - our own script
            ["bash", str(self.repo / "scripts/check-keys.sh")],  # noqa: S607
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
        ).returncode
        self.assertEqual(code, 0)

    def test_every_key_that_is_taken_is_ok_and_nothing_is_changed(self) -> None:
        mail = (self.sign_in_mail.server_address[1], self.alert_mail.server_address[1])

        code, found, output = self.run_check(self.settings(self.web.url, mail), hosts=self.web.url)

        self.assertEqual(code, 0, output)
        self.assertEqual(self.words(found), {"ok"}, output)
        self.assertEqual(found["alert webhook"], "not checked")
        self.assertEqual(len(found), 13)
        # One call each, and only reading: the one POST is MCP's way of listing what there is.
        self.assertEqual(len(self.web.calls), len(ANSWERS))
        posts = [(path, body) for method, path, _, body in self.web.calls if method == "POST"]
        self.assertEqual([path for path, _ in posts], ["/api/mcp"])
        self.assertIn(b'"tools/list"', posts[0][1])
        for server in (self.sign_in_mail, self.alert_mail):
            self.assertIn("AUTH", server.commands)
            self.assertFalse({"MAIL", "RCPT", "DATA"} & set(server.commands))
        chat = next(path for _, path, _, _ in self.web.calls if "getChat" in path)
        self.assertEqual(parse_qs(urlsplit(chat).query), {"chat_id": ["42"]})

    def test_a_key_that_is_turned_down_is_refused(self) -> None:
        self.web.mode = "refuse"
        self.sign_in_mail.accept = self.alert_mail.accept = False
        mail = (self.sign_in_mail.server_address[1], self.alert_mail.server_address[1])

        for status in (401, 403):
            self.web.status = status
            code, found, output = self.run_check(
                self.settings(self.web.url, mail), hosts=self.web.url
            )

            self.assertEqual(code, 1, output)
            self.assertEqual(self.words(found), {"refused"}, output)

    def test_no_password_goes_to_a_mail_server_with_an_unknown_certificate(self) -> None:
        mail = (self.sign_in_mail.server_address[1], self.alert_mail.server_address[1])

        _, found, output = self.run_check(
            self.settings(self.web.url, mail), hosts=self.web.url, trusted=False
        )

        self.assertEqual(found["sign-in e-mail server"], "unreachable", output)
        self.assertEqual(found["alert e-mail server"], "unreachable", output)
        self.assertNotIn("AUTH", self.sign_in_mail.commands + self.alert_mail.commands)

    def test_a_service_that_gives_no_proper_answer_is_unreachable(self) -> None:
        gone = f"http://127.0.0.1:{closed_port()}"
        mail = (closed_port(), closed_port())

        for mode in ("closed", "garbage", "redirect", "page", "hang"):
            with self.subTest(mode):
                self.web.mode, self.web.calls = mode, []
                url = gone if mode == "closed" else self.web.url
                code, found, output = self.run_check(
                    self.settings(url, mail), hosts=url, seconds=1 if mode == "hang" else 5
                )

                self.assertEqual(code, 1, output)
                # OpenBB says "no data" without a body, so there any 200 is good.
                if mode == "page":
                    self.assertEqual(found.pop("OpenBB"), "ok", output)
                self.assertEqual(self.words(found), {"unreachable"}, output)
                if mode == "redirect":
                    self.assertFalse([c for c in self.web.calls if c[1].startswith("/elsewhere")])

    def test_a_key_that_breaks_the_request_itself_stays_hidden(self) -> None:
        # Python's own errors quote a header or an address that they can't send.
        broken = {
            "GEMINI_API_KEY": "QZXJ\x01\rQZXJ",
            "FINNHUB_API_KEY": "QZXJ\u2019QZXJ",
            "FRED_API_KEY": "QZXJ QZXJ",
            "HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN": "QZXJ\u2019 /?#QZXJ",
            "HARNESS_NOTIFY_TELEGRAM_CHAT_ID": "42",
            "WORLDMONITOR_URL": "http://[QZXJ",
            "WORLDMONITOR_API_KEY": "QZXJ",
            "MLFLOW_TRACKING_URI": "file:///QZXJ",
            "SMTP_HOST": "QZXJ..invalid",
            "SMTP_PORT": "QZXJ",
            "SMTP_USERNAME": "QZXJ",
            "SMTP_PASSWORD": "QZXJ",
        }

        self.web.mode = "refuse"
        code, found, output = self.run_check(broken, hosts=self.web.url)

        self.assertEqual(code, 1, output)
        self.assertNotIn("ok", found.values(), output)

    def test_quotes_around_a_value_are_not_part_of_it(self) -> None:
        self.run_check({"FINNHUB_API_KEY": '"QZXJFINNHUBQZXJ"'}, hosts=self.web.url)

        self.assertEqual(self.web.calls[0][2]["X-Finnhub-Token"], "QZXJFINNHUBQZXJ")

    def test_the_address_that_only_docker_knows_is_asked_on_this_computer(self) -> None:
        values = {
            "WORLDMONITOR_URL": "http://worldmonitor:8080",
            "WORLDMONITOR_API_KEY": "QZXJWORLDQZXJ",
            "WM_PORT": str(self.web.server_address[1]),
        }

        _, found, output = self.run_check(values, hosts=self.web.url)

        self.assertEqual(found["WorldMonitor"], "ok", output)

    def test_an_argument_is_not_repeated(self) -> None:
        run = subprocess.run(  # noqa: S603 - our own script
            ["bash", str(self.repo / "scripts/check-keys.sh"), "QZXJ"],  # noqa: S607
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("QZXJ", run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
