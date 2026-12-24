from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import pytest
from api_support import Connect

INLINE = "document.documentElement.dataset.theme='dark'"
PAGE = (
    "<!doctype html><script>" + INLINE + "</script>"
    '<script type="module" src="/assets/index-BxY7_z-9.js"></script><div id="root"></div>'
)


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(PAGE)
    (folder / "assets/index-BxY7_z-9.js").write_text("console.log(1)")
    (folder / "assets/plain.js").write_text("1")
    (folder / "favicon.svg").write_text("<svg/>")
    (folder / ".env").write_text("SECRET=1")
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
    return folder


async def test_pages_and_caching(connect: Connect, dist: Path) -> None:
    async with connect(web_dist_dir=dist, harness_password="correct horse battery") as client:
        for path in ("/", "/index.html", "/paper", "/research/runs/12"):
            reply = await client.get(path)
            assert (reply.status_code, reply.text) == (200, PAGE), path
            assert reply.headers["cache-control"] == "no-cache"
        policy = reply.headers["content-security-policy"]
        digest = base64.b64encode(hashlib.sha256(INLINE.encode()).digest()).decode()
        assert f"script-src 'self' 'sha256-{digest}';" in policy
        assert "frame-ancestors 'none'" in policy and "object-src 'none'" in policy
        assert reply.headers["x-frame-options"] == "DENY"
        assert reply.headers["x-content-type-options"] == "nosniff"

        script = await client.get("/assets/index-BxY7_z-9.js")
        assert "immutable" in script.headers["cache-control"]
        assert "javascript" in script.headers["content-type"]
        assert (await client.get("/assets/plain.js")).headers["cache-control"] == "no-cache"
        icon = await client.get("/favicon.svg")
        assert icon.headers["cache-control"] == "no-cache"
        again = await client.get("/favicon.svg", headers={"If-None-Match": icon.headers["etag"]})
        assert again.status_code == 304
        assert (await client.head("/paper")).status_code == 200
        # The view is in the query, so a link or a reload gets the page whatever it holds.
        for query in ("symbol=BSE:M%26M&dock=news", "symbol=../../.env", "x=/api/v1/a.js", "a=%00"):
            reply = await client.get(f"/?{query}")
            assert (reply.status_code, reply.text) == (200, PAGE), query
            assert reply.headers["cache-control"] == "no-cache"
        # The API keeps its own rules.
        assert (await client.get("/api/v1/paper/account")).status_code == 401
        assert (await client.get("/healthz")).json() == {"status": "ok"}


@pytest.mark.parametrize(
    "path",
    [
        "/assets/gone-12345678.js",
        "/missing.js",
        "/.env",
        "/assets/../.env",
        "/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/%2e%2e%2f%2e%2e%2f%2e%2e%2fetc/passwd",
        "//etc/passwd",
        "/%00",
        "/link.txt",
        "/api/v1/nothing",
        "/api",
    ],
)
async def test_nothing_else_gets_out(connect: Connect, dist: Path, path: str) -> None:
    async with connect(web_dist_dir=dist) as client:
        reply = await client.get(httpx_raw(path))
        assert "SECRET" not in reply.text and "root:" not in reply.text
        assert reply.status_code == 404 or reply.text == PAGE
        if path.startswith("/api") or "." in path.rpartition("/")[2]:
            assert reply.status_code == 404
            assert reply.json()["error"]["code"] == "not_found"


def httpx_raw(path: str) -> str:
    return f"http://localhost{path}"


async def test_methods_and_a_missing_build(connect: Connect, dist: Path, tmp_path: Path) -> None:
    async with connect(web_dist_dir=dist) as client:
        assert (await client.post("/paper")).status_code == 405
        assert (await client.get("/api/v1/chat")).status_code == 405
    with pytest.raises(ValueError, match="Build the web app"):
        async with connect(web_dist_dir=tmp_path):
            pass
