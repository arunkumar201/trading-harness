"""OpenID Connect, the part that talks to a company's sign-in provider. It knows nothing of our
users.

The authorization code flow with PKCE (RFC 7636). ``jwt`` checks the ID token's signature, issuer,
audience and times; what it leaves to its caller, the nonce, ``azp`` and the age of the sign-in, is
checked here. The access token is never used, so it is thrown away.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote_plus, urlencode, urlsplit

import jwt
import structlog
from pydantic import BaseModel, Field, ValidationError

from harness_api.outbound import PublicWeb, Unreachable, is_web_address

log = structlog.get_logger("harness_api.auth")

# Only keys that the provider alone holds. One made from the client secret (HS256), or none at all,
# is refused, whatever the provider or the token says.
ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
LEEWAY = 60
"""Seconds by which the provider's clock may be off."""
_TOKENS = jwt.PyJWT({"enforce_minimum_key_length": True})  # else a short key is only a warning
_KEEP_SECONDS = 600.0
_CODE = re.compile(r"[a-z_]{1,40}")


class Refused(Exception):
    """This sign-in doesn't count. The text is ours and safe to show."""


@dataclass(frozen=True, slots=True)
class Provider:
    issuer: str
    authorize_url: str
    token_url: str
    keys_url: str
    login_in_header: bool
    names_itself: bool  # adds ``iss`` to its answer (RFC 9207), so one without it isn't its own


@dataclass(frozen=True, slots=True)
class Client:
    """This organisation's registration at its provider."""

    id: str
    secret: str | None
    redirect_uri: str


@dataclass(frozen=True, slots=True)
class Ticket:
    """The one-time values of one sign-in. All come from a random id that only the browser holds."""

    id: str

    def _part(self, what: str) -> str:
        made = hmac.new(self.id.encode(), what.encode(), hashlib.sha256).digest()
        return urlsafe_b64encode(made).rstrip(b"=").decode()

    @property
    def state(self) -> str:
        return self._part("state")

    @property
    def nonce(self) -> str:
        return self._part("nonce")

    @property
    def verifier(self) -> str:
        return self._part("verifier")

    @property
    def challenge(self) -> str:
        made = hashlib.sha256(self.verifier.encode()).digest()
        return urlsafe_b64encode(made).rstrip(b"=").decode()


class Claims(BaseModel):
    """What the ID token says, once it was checked."""

    sub: str = Field(min_length=1, max_length=255)
    nonce: str
    azp: str | None = None
    auth_time: int | None = None
    email: str | None = Field(default=None, max_length=254)
    email_verified: bool | None = None
    xms_edov: bool | None = Field(
        default=None, description="Microsoft Entra's way to say that the address was checked."
    )
    preferred_username: str | None = None

    @property
    def checked_email(self) -> str | None:
        """Without the provider's word that it is theirs, an address proves nothing."""
        return self.email if self.email_verified or self.xms_edov else None

    @property
    def proved_at(self) -> datetime | None:
        """When the person last showed the provider who they are."""
        if self.auth_time is None:
            return None
        return datetime.fromtimestamp(min(self.auth_time, time.time()), UTC)


NOT_FOUND = (
    "No sign-in provider answered at this address. It must start with https:// and be on the "
    "public internet."
)


class OpenId:
    def __init__(self, web: PublicWeb) -> None:
        self._web = web
        self._found: dict[str, tuple[float, Provider]] = {}

    async def discover(self, issuer: str, *, again: bool = False) -> Provider:
        """The provider's own description of itself. ``again`` asks it even if we just did."""
        asked, found = self._found.get(issuer, (0.0, None))
        if found is not None and not again and time.monotonic() - asked < _KEEP_SECONDS:
            return found
        address = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
        if not is_web_address(issuer) or urlsplit(issuer).query:
            raise Refused(NOT_FOUND)
        try:
            status, about = await self._web.json(address)
        except Unreachable:
            raise Refused(NOT_FOUND) from None
        provider = _read(about) if status == 200 else None
        if provider is None:
            raise Refused(NOT_FOUND)
        if provider.issuer.rstrip("/") != issuer.rstrip("/"):
            raise Refused(
                "The provider gives another address as its own. Copy the issuer from its settings."
            )
        if len(self._found) >= 256:
            self._found.clear()
        self._found[issuer] = self._found[provider.issuer] = (time.monotonic(), provider)
        return provider

    def address(self, provider: Provider, client: Client, ticket: Ticket, max_age: int) -> str:
        """Where the browser goes. ``max_age`` 0 makes the provider ask who they are again."""
        query = {
            "response_type": "code",
            "client_id": client.id,
            "redirect_uri": client.redirect_uri,
            "scope": "openid email profile",
            "state": ticket.state,
            "nonce": ticket.nonce,
            "code_challenge": ticket.challenge,
            "code_challenge_method": "S256",
            "max_age": str(max_age),
        }
        if max_age == 0:
            query["prompt"] = "login"
        joined = "&" if urlsplit(provider.authorize_url).query else "?"
        return f"{provider.authorize_url}{joined}{urlencode(query)}"

    async def redeem(self, provider: Provider, client: Client, ticket: Ticket, code: str) -> Claims:
        """Trade the code for an ID token, and check that token."""
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": client.redirect_uri,
            "code_verifier": ticket.verifier,
        }
        login = None
        if client.secret is None:
            form["client_id"] = client.id
        elif provider.login_in_header:
            login = (quote_plus(client.id), quote_plus(client.secret))
        else:
            form |= {"client_id": client.id, "client_secret": client.secret}
        try:
            status, answer = await self._web.json(provider.token_url, form=form, login=login)
            token = answer.get("id_token")
            if status != 200 or not isinstance(token, str):
                said = str(answer.get("error", ""))
                log.warning("company_code_refused", error=said if _CODE.fullmatch(said) else "")
                raise Refused(
                    "Your company's sign-in didn't accept the answer it gave. Try again. If it "
                    "keeps failing, an admin should check the client id and secret."
                )
            status, keys = await self._web.json(provider.keys_url)
        except Unreachable:
            raise Refused(
                "Your company's sign-in isn't answering. Try again in a moment."
            ) from None
        return check(token, keys if status == 200 else {}, provider.issuer, client.id, ticket.nonce)


def check(token: str, keys: dict[str, Any], issuer: str, client_id: str, nonce: str) -> Claims:
    """The claims of an ID token that this provider signed for us, for this sign-in."""
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        if algorithm not in ALGORITHMS:
            raise jwt.InvalidAlgorithmError
        payload = _TOKENS.decode(
            token,
            _key(keys, header.get("kid"), algorithm),
            algorithms=[algorithm],
            audience=client_id,
            issuer=issuer,
            leeway=LEEWAY,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
        )
        claims = Claims.model_validate(payload)
        # A token for several audiences must say that it was made for us (OpenID Connect 3.1.3.7).
        for_others = isinstance(payload["aud"], list) and len(payload["aud"]) > 1
        if claims.azp not in ((client_id,) if for_others else (client_id, None)):
            raise jwt.InvalidAudienceError
        if not hmac.compare_digest(claims.nonce.encode(), nonce.encode()):
            raise jwt.InvalidTokenError
    except (jwt.PyJWTError, ValidationError, ValueError) as error:
        log.warning("company_token_refused", reason=type(error).__name__)
        raise Refused(
            "The answer of your company's sign-in didn't pass our checks, so nobody was signed in. "
            "Try again."
        ) from None
    return claims


def _key(keys: dict[str, Any], kid: object, algorithm: str) -> jwt.PyJWK:
    listed = keys.get("keys")
    fits = [
        key
        for key in (listed if isinstance(listed, list) else [])
        if isinstance(key, dict)
        and key.get("use") in (None, "sig")
        and key.get("alg") in (None, algorithm)
        and key.get("kty") != "oct"
        and (kid is None or key.get("kid") == kid)
    ]
    if len(fits) != 1:  # none, or nothing in the token says which
        raise jwt.InvalidKeyError
    return jwt.PyJWK(fits[0], algorithm)


def _read(about: dict[str, Any]) -> Provider | None:
    names = ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")
    urls = [about.get(name) for name in names]
    if not all(isinstance(url, str) and is_web_address(url) for url in urls):
        return None
    ways = about.get("token_endpoint_auth_methods_supported")
    in_header = not isinstance(ways, list) or "client_secret_basic" in ways
    issuer, authorize, token, keys = map(str, urls)
    return Provider(
        issuer,
        authorize,
        token,
        keys,
        login_in_header=in_header,
        names_itself=about.get("authorization_response_iss_parameter_supported") is True,
    )
