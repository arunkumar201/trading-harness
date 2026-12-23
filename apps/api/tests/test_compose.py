"""The Docker files must run one writer and released images. No Docker needed."""

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parents[3]


class _Loader(yaml.SafeLoader):
    """Reads Compose's ``!reset`` tag as a plain value."""


_Loader.add_constructor("!reset", lambda loader, node: None)


def _services(path: str) -> dict[str, Any]:
    text = (ROOT / path).read_text()
    return yaml.load(text, _Loader)["services"]  # noqa: S506 - a safe loader


def test_the_api_sends_writes_to_the_core_process() -> None:
    services = _services("compose.yaml")
    assert services["api"]["environment"]["CORE_URL"] == "http://core:8001"
    assert services["core"]["environment"]["CORE_HOST"] == "0.0.0.0"  # noqa: S104 - in a container
    for name in ("core", "market", "worker"):  # only the API forwards
        assert "CORE_URL" not in services[name]["environment"]


def test_the_api_reads_the_browser_address_from_the_web_server() -> None:
    # Without it every browser has nginx's address, and five bad passwords lock everyone out.
    # Only that container is believed: a wildcard would let anyone choose the address they count as.
    api = _services("compose.yaml")["api"]["environment"]
    assert api["TRUSTED_PROXY"] == "web"
    assert "FORWARDED_ALLOW_IPS" not in api


def test_a_release_runs_no_locally_built_app_image() -> None:
    release = _services("infra/deploy/compose.release.yaml")
    base = _services("compose.yaml")
    built = [n for n, s in base.items() if s.get("image", "").startswith("trading-harness/api:")]
    assert set(built) == {"api", "core", "market", "worker"}
    for name in built:
        assert release[name]["image"].startswith("${API_IMAGE:?"), name
    deploy = (ROOT / "infra/deploy/deploy.sh").read_text()
    assert "for service in api web market core worker; do" in deploy
