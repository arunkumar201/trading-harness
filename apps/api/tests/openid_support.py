"""A small sign-in provider and a small mail server, for tests only. Neither opens a connection."""

from __future__ import annotations

import base64
import hashlib
import json
import smtplib
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any
from urllib.parse import parse_qs, unquote_plus, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from harness_monitoring.notify.settings import EmailSettings

ISSUER = "https://login.example"
CLIENT_ID = "trading"
CLIENT_SECRET = "a secret/with+signs"  # pragma: allowlist secret
RAVI = {"sub": "ravi-1", "email": "ravi@acme.example", "email_verified": True}


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class FakeProvider(httpx.AsyncBaseTransport):
    """``claims`` and ``header`` overwrite what an ID token says. A claim of None is left out."""

    claims: dict[str, Any] = field(default_factory=dict)
    about: dict[str, Any] = field(default_factory=dict)
    algorithm: str = "RS256"
    key: Any = field(default_factory=_key)
    signs_with: Any = None
    secret: str | None = CLIENT_SECRET
    down: bool = False
    asked: list[str] = field(default_factory=list)
    used: set[str] = field(default_factory=set)

    def visit(self, url: str, **person: Any) -> dict[str, str]:
        """What the browser brings back after this person signed in there."""
        asked = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        assert asked["response_type"] == "code" and asked["code_challenge_method"] == "S256"
        assert asked["client_id"] == CLIENT_ID and "openid" in asked["scope"].split()
        kept = {name: asked[name] for name in ("nonce", "code_challenge", "redirect_uri")}
        kept |= {"person": {**RAVI, "auth_time": int(time.time()), **person}}
        code = base64.urlsafe_b64encode(json.dumps(kept).encode()).decode()
        return {"code": code, "state": asked["state"], "iss": ISSUER}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(path)
        if self.down or request.url.host != "login.example":
            raise httpx.ConnectError("refused", request=request)
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json=self._about())
        if path == "/keys":
            return httpx.Response(200, json={"keys": [self._public()]})
        if path == "/token":
            return self._token(request)
        return httpx.Response(404, json={})

    def _about(self) -> dict[str, Any]:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/keys",
            "authorization_response_iss_parameter_supported": True,
            **self.about,
        }

    def _public(self) -> dict[str, Any]:
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {**public, "kid": "one", "use": "sig"}

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        if self.secret is None:
            assert form["client_id"] == CLIENT_ID and "authorization" not in request.headers
        else:
            _, _, login = request.headers["authorization"].partition(" ")
            name, _, secret = base64.b64decode(login).decode().partition(":")
            if (unquote_plus(name), unquote_plus(secret)) != (CLIENT_ID, self.secret):
                return httpx.Response(401, json={"error": "invalid_client"})
        kept = json.loads(base64.urlsafe_b64decode(form["code"]))
        made = hashlib.sha256(form["code_verifier"].encode()).digest()
        proof = base64.urlsafe_b64encode(made).rstrip(b"=").decode()
        wrong = proof != kept["code_challenge"] or form["redirect_uri"] != kept["redirect_uri"]
        if wrong or form["code"] in self.used or form["grant_type"] != "authorization_code":
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.used.add(form["code"])
        now = int(time.time())
        said = {"iss": ISSUER, "aud": CLIENT_ID, "iat": now, "exp": now + 300}
        said |= {"nonce": kept["nonce"], **kept["person"], **self.claims}
        payload = {name: value for name, value in said.items() if value is not None}
        key = None if self.algorithm == "none" else self.signs_with or self.key
        signed = jwt.encode(payload, key, self.algorithm, headers={"kid": "one"})
        return httpx.Response(200, json={"id_token": signed, "access_token": "never used"})


@dataclass
class FakeSmtp:
    """Give it as ``Overrides.send_mail``."""

    sent: list[EmailMessage] = field(default_factory=list)
    broken: bool = False

    def __call__(self, message: EmailMessage, settings: EmailSettings, timeout: float) -> None:
        if self.broken:
            raise smtplib.SMTPServerDisconnected("gone")
        self.sent.append(message)

    def to(self, address: str) -> list[EmailMessage]:
        return [message for message in self.sent if message["To"] == address]


def secret_in(message: EmailMessage) -> str:
    """What stands after ``#`` in the link of an e-mail."""
    text = message.get_content()
    assert "https://trade.example/join#" in text
    return str(text.split("https://trade.example/join#")[1].split()[0])
