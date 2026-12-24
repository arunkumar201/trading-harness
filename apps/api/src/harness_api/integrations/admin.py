"""What an admin sees and changes. Each change is written with its audit row or not at all."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from harness.tools import Health
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError

from harness_api.context import caller
from harness_api.db import SWITCHED, IntegrationRow, IntegrationStatusRow
from harness_api.http import ApiError
from harness_api.integrations.catalogue import catalogue
from harness_api.integrations.parts import ask_service
from harness_api.integrations.spec import AnySpec, IntegrationSettings, ProcessName, State
from harness_api.integrations.switches import Switch, on_sample, overall, per_process, switch_of

if TYPE_CHECKING:
    from harness_api.services import Services

type SettingValue = bool | int | float | str | list[str]


class IntegrationSummary(BaseModel):
    id: str
    title: str
    on: bool = Field(description="Whether its screens and tools work now")
    state: State


class IntegrationSummaries(BaseModel):
    integrations: list[IntegrationSummary]


class EnvValueView(BaseModel):
    name: str
    label: str
    required: bool
    set: bool


class IntegrationProcess(BaseModel):
    process: ProcessName
    state: State
    detail: str
    checked_at: datetime | None


class IntegrationView(BaseModel):
    id: str
    title: str
    summary: str
    category: str
    licence: str
    setup: str
    adds: list[str] = Field(description="What people get, and what stops when it is turned off")
    enabled: bool
    state: State
    detail: str
    checked_at: datetime | None
    revision: int = Field(description="Send it back with a change")
    settings: dict[str, SettingValue]
    settings_schema: dict[str, Any] = Field(description="JSON Schema of `settings`")
    env: list[EnvValueView] = Field(description="What only .env may hold. Never the values")
    processes: list[IntegrationProcess]
    updated_by: str | None
    updated_at: datetime | None


class IntegrationList(BaseModel):
    integrations: list[IntegrationView]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntegrationChange(_Body):
    revision: int = Field(ge=0, description="Of the version that was changed")
    enabled: bool | None = None
    settings: dict[str, SettingValue] | None = Field(
        default=None, description="Only the ones to change"
    )


class IntegrationTest(_Body):
    settings: dict[str, SettingValue] | None = Field(
        default=None, description="To try before they are saved"
    )


class IntegrationTestResult(BaseModel):
    ok: bool
    health: Health
    detail: str


def find(integration: str) -> AnySpec:
    spec = catalogue().get(integration)
    if spec is None:
        raise ApiError(404, "not_found", "There is no integration with that id.")
    return spec


def summaries(services: Services) -> IntegrationSummaries:
    switches = services.integrations
    return IntegrationSummaries(
        integrations=[
            IntegrationSummary(
                id=spec.id,
                title=spec.title,
                on=switches.is_on(spec.id),
                state=switches.state(spec.id),
            )
            for spec in catalogue().values()
        ]
    )


async def views(services: Services, specs: Sequence[AnySpec]) -> list[IntegrationView]:
    ids = [spec.id for spec in specs]
    async with services.sessions() as session:
        saved = select(IntegrationRow).where(IntegrationRow.id.in_(ids))
        rows = {row.id: row for row in await session.scalars(saved)}
        told = select(IntegrationStatusRow).where(IntegrationStatusRow.id.in_(ids))
        reports = list(await session.scalars(told))
    return [_view(services, spec, rows.get(spec.id), reports) for spec in specs]


def _view(
    services: Services,
    spec: AnySpec,
    row: IntegrationRow | None,
    reports: Sequence[IntegrationStatusRow],
) -> IntegrationView:
    env = services.settings
    switch = switch_of(spec, row, env)
    processes = per_process(spec, switch, reports, datetime.now(UTC))
    worst = overall(switch, processes)
    checked = [one.checked_at for one in processes if one.checked_at]
    return IntegrationView(
        id=spec.id,
        title=spec.title,
        summary=spec.summary,
        category=spec.category,
        licence=spec.licence,
        setup=spec.setup,
        adds=list(spec.adds),
        enabled=switch.on,
        state=worst.state if worst else "off",
        detail=worst.detail if worst else "Turned off.",
        checked_at=min(checked, default=None),
        revision=switch.revision,
        settings=switch.settings.model_dump(mode="json"),
        settings_schema=spec.settings.model_json_schema(),
        env=[
            EnvValueView(
                name=value.name,
                label=value.label,
                required=value.required,
                set=env.env_value(value.name) is not None,
            )
            for value in spec.env
        ],
        processes=[
            IntegrationProcess(
                process=one.process, state=one.state, detail=one.detail, checked_at=one.checked_at
            )
            for one in processes
        ],
        updated_by=switch.updated_by,
        updated_at=switch.updated_at,
    )


async def change(services: Services, integration: str, wanted: IntegrationChange) -> None:
    spec = find(integration)
    try:
        async with services.sessions.begin() as session:
            row = await session.scalar(
                select(IntegrationRow).where(IntegrationRow.id == spec.id).with_for_update()
            )
            old = switch_of(spec, row, services.settings)
            if old.revision != wanted.revision:
                raise _changed_meanwhile()
            new = replace(old, settings=_settings(spec, old, wanted.settings))
            if wanted.enabled is not None:
                new = replace(new, on=wanted.enabled)
            values = {
                "enabled": new.on,
                "settings": new.settings.model_dump(mode="json"),
                "revision": old.revision + 1,
                "updated_by": caller().actor,
                "updated_at": datetime.now(UTC),
            }
            if row is None:
                await session.execute(insert(IntegrationRow).values(id=spec.id, **values))
            else:
                mine = (IntegrationRow.id == spec.id, IntegrationRow.revision == old.revision)
                written = await session.scalar(
                    update(IntegrationRow)
                    .where(*mine)
                    .values(**values)
                    .returning(IntegrationRow.id)
                )
                if written is None:  # SQLite has no FOR UPDATE
                    raise _changed_meanwhile()
            await services.audit.add(
                session,
                _action(old, new),
                target=f"integration:{spec.id}",
                before=_audited(old),
                after=_audited(new),
            )
            if session.get_bind().dialect.name == "postgresql":
                await session.execute(text(f"NOTIFY {SWITCHED}"))
    except IntegrityError:  # two first changes at one moment
        raise _changed_meanwhile() from None
    await services.integrations.apply()
    await services.integrations.check()


async def test(
    services: Services, integration: str, wanted: IntegrationTest
) -> IntegrationTestResult:
    spec = find(integration)
    async with services.sessions() as session:
        row = await session.get(IntegrationRow, spec.id)
    switch = switch_of(spec, row, services.settings)
    settings = _settings(spec, switch, wanted.settings)
    health, detail = await ask_service(services, spec, settings)
    works = health is Health.OK or (
        health is Health.DEGRADED and on_sample(spec, services.settings)
    )
    return IntegrationTestResult(ok=works, health=health, detail=detail)


def _changed_meanwhile() -> ApiError:
    return ApiError(409, "conflict", "Someone else changed this meanwhile. Look at it again.")


def _action(
    old: Switch, new: Switch
) -> Literal["integration.on", "integration.off", "integration.settings"]:
    if old.on == new.on:
        return "integration.settings"
    return "integration.on" if new.on else "integration.off"


def _audited(switch: Switch) -> dict[str, Any]:
    return {"enabled": switch.on, "settings": switch.settings.model_dump(mode="json")}


def _settings(
    spec: AnySpec, old: Switch, wanted: Mapping[str, SettingValue] | None
) -> IntegrationSettings:
    if wanted is None:
        return old.settings
    try:
        settings: IntegrationSettings = spec.settings.model_validate(
            old.settings.model_dump() | dict(wanted)
        )
        return settings
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in one['loc']) or 'settings'}: {one['msg']}"
            for one in error.errors()[:5]
        )
        raise ApiError(422, "invalid_request", f"These settings don't fit: {problems}") from None
