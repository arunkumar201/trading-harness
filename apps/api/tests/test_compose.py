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
    assert set(built) == {"api", "core", "market", "worker", "notifier"}
    for name in built:
        assert release[name]["image"].startswith("${API_IMAGE:?"), name
    deploy = (ROOT / "infra/deploy/deploy.sh").read_text()
    assert "for service in api web market core worker notifier; do" in deploy


def test_only_the_https_container_may_say_who_the_caller_is() -> None:
    # nginx believes X-Forwarded-For on port 8081, so nothing outside Docker may reach that port.
    services = _services("compose.yaml")
    assert all(not port.endswith(":8081") for port in services["web"]["ports"])
    caddy = (ROOT / "infra/https/Caddyfile").read_text()
    assert "reverse_proxy web:8081" in caddy
    assert "header_up X-Forwarded-For {client_ip}" in caddy


def test_only_the_backup_reaches_the_socket_of_the_superuser() -> None:
    services = _services("compose.yaml")
    using = {n for n, s in services.items() if "postgres-socket:" in str(s.get("volumes"))}
    assert using == {"postgres", "backup"}


def test_every_alert_has_a_page_and_every_process_is_watched() -> None:
    rules = yaml.safe_load((ROOT / "infra/observability/alerts.yml").read_text())
    for rule in (rule for group in rules["groups"] for rule in group["rules"]):
        page = rule["annotations"]["runbook_url"].rpartition("/")[2]
        assert (ROOT / "docs/runbooks" / page).is_file(), rule["alert"]
    prometheus = yaml.safe_load((ROOT / "infra/observability/prometheus.yml").read_text())
    jobs = {job["job_name"] for job in prometheus["scrape_configs"]}
    assert jobs >= {"api", "core", "market", "worker", "notifier", "backup", "postgres", "redis"}
