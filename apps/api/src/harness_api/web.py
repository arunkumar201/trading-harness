"""Serves the built web app. Hashed files are cached for a year and index.html never is.

Any other path gets index.html, because the app does its own routing in the browser.

It runs only for paths that no API route took.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

from anyio import to_thread
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

_HASHED = re.compile(r"^assets/(?:.+/)?[^/]+-[A-Za-z0-9_-]{8,}\.[A-Za-z0-9.]+$")
_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script>", re.DOTALL | re.I)
_NO_CACHE = "no-cache"
_FOREVER = "public, max-age=31536000, immutable"


def content_policy(page: str) -> str:
    """Scripts only from our own files, plus the inline ones that are in our own index.html.

    Styles allow inline: the component library adds style tags while it runs. A style can't call
    the API, and connect-src keeps everything on this origin.
    """
    hashes = "".join(
        f" 'sha256-{base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()}'"
        for body in _INLINE_SCRIPT.findall(page)
    )
    return "; ".join(
        (
            "default-src 'self'",
            f"script-src 'self'{hashes}",
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data: blob:",
            "font-src 'self' data:",
            "connect-src 'self'",
            "worker-src 'self' blob:",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        )
    )


class WebApp:
    def __init__(self, folder: Path) -> None:
        self._files = StaticFiles(directory=folder)  # refuses paths and links that lead outside
        self._index = folder / "index.html"
        self._seen: tuple[int, str] = (0, "")

    def _policy(self) -> str:
        changed = self._index.stat().st_mtime_ns
        if self._seen[0] != changed:
            self._seen = (changed, content_policy(self._index.read_text("utf-8")))
        return self._seen[1]

    async def _respond(self, scope: Scope) -> Response:
        path = scope["path"]
        parts = path.split("/")
        # An unknown API path is an error and never the web page. Hidden files are never served.
        if parts[1:2] == ["api"] or "\0" in path or any(p.startswith(".") for p in parts):
            raise HTTPException(404)
        if scope["method"] not in ("GET", "HEAD"):
            raise HTTPException(405)
        name = path.strip("/")
        policy = await to_thread.run_sync(self._policy)
        try:
            response = await self._files.get_response(name or "index.html", scope)
        except HTTPException as error:
            # A missing file must stay an error, or a browser would run the page as a script.
            if error.status_code != 404 or name.startswith("assets/") or "." in parts[-1]:
                raise
            response = await self._files.get_response("index.html", scope)
            name = ""
        response.headers["Cache-Control"] = _FOREVER if _HASHED.match(name) else _NO_CACHE
        response.headers["Content-Security-Policy"] = policy
        return response

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = await self._respond(scope)
        await response(scope, receive, send)
