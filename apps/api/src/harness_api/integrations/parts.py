"""What the API and the worker start: the connector of an integration. Its tools join the chat."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any

from harness.tools import Connector, Health

from harness_api.integrations.spec import AnySpec, IntegrationSettings
from harness_api.integrations.switches import Parts, health_within, missing_env, on_sample

if TYPE_CHECKING:
    from harness_api.services import Services


class Connectors(Parts):
    def __init__(self, services: Services) -> None:
        self._services = services
        self._running: dict[str, Connector] = {}

    async def start(self, spec: AnySpec, settings: IntegrationSettings) -> None:
        if spec.connect is None:
            return
        connector = await spec.connect(self._services, settings)
        self._running[spec.id] = connector
        self._services.registry.put(connector)

    async def stop(self, spec: AnySpec) -> None:
        connector = self._running.pop(spec.id, None)
        if connector is not None:
            self._services.registry.switch_off(connector.name)
            await _close(connector)

    async def health(self, spec: AnySpec) -> tuple[Health, str]:
        connector = self._running.get(spec.id)
        return await connector.status() if connector else (Health.OK, "Running.")


async def ask_service(
    services: Services, spec: AnySpec, settings: IntegrationSettings
) -> tuple[Health, str]:
    """Ask the service with these settings. Nothing is saved, and what runs goes on as it is."""
    return await health_within(_ask(services, spec, settings))


async def _ask(
    services: Services, spec: AnySpec, settings: IntegrationSettings
) -> tuple[Health, str]:
    missing = missing_env(spec, services.settings)
    if missing and not on_sample(spec, services.settings):
        return Health.NOT_CONFIGURED, missing
    if spec.check is not None:
        return await spec.check(services, settings)
    if spec.connect is None:
        return Health.OK, "It has no service to connect to."
    connector = await spec.connect(services, settings)
    try:
        return await connector.status()
    finally:
        await _close(connector)


async def _close(connector: Any) -> None:
    close: Any = getattr(connector, "close", None)
    if close is not None:
        done: Awaitable[None] = close()
        await done
