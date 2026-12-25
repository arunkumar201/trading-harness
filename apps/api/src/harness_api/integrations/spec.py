"""What one integration tells the app about itself. ``catalogue/`` has one file for each.

``market`` reads these files too, and it may never load an AI client. So import only light things at
the top of such a file, and the rest inside its functions.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from harness.tools import Connector, Health
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from fastapi import APIRouter
    from harness_market import MarketFeed

    from harness_api.permission import Permission
    from harness_api.services import Services
    from harness_api.settings import Settings
    from harness_api.worker.runner import JobFunction
    from harness_api.worker.scheduler import Plan

ProcessName = Literal["api", "worker", "market"]
State = Literal["off", "needs_setup", "starting", "live", "degraded", "error"]


class IntegrationSettings(BaseModel):
    """What an admin may change on the screen: plain numbers, texts, choices and lists of texts.

    Give every field a default, a title and its limits: the form is made from them. A key or an
    address is never one of them. It goes in ``.env``, see ``EnvValue``.
    """

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True, slots=True)
class EnvValue:
    """Something that only ``.env`` may hold. The screen says only whether it is set."""

    name: str
    label: str
    required: bool = True
    secret: bool = True  # never logged


@dataclass(frozen=True, slots=True)
class IntegrationJob:
    """Work for the worker. ``plan`` is what queues it by the clock, if anything does."""

    run: JobFunction
    plan: Plan | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IntegrationSpec[S: IntegrationSettings]:
    id: str
    title: str
    summary: str
    category: Literal["news", "data", "research", "signals", "execution", "alerts", "platform"]
    licence: str
    """The licence, how it lets us use the project, and the terms of its data."""
    adds: tuple[str, ...]
    """What people get, one line each. It is also the list of what stops when it is turned off."""
    settings: type[S]
    env: tuple[EnvValue, ...] = ()
    setup: str = ""
    """What to do on the server first, such as the script to run."""
    has_sample: bool = False
    """It can show made-up figures, marked as such. It does while its address is missing and the
    prices of the app are made up too, never beside real ones. See ``on_sample``."""
    processes: tuple[ProcessName, ...] = ("api",)
    """The ones that do something with it. It is live when each of them says so."""

    on_by_default: Callable[[Settings], bool] = lambda env: False
    """Asked until an admin has first used the switch. Only for what ``.env`` turned on before."""
    defaults: Callable[[Settings], S] | None = None
    """Its settings until then, where ``.env`` has them. Otherwise the defaults of ``settings``."""

    # Each of these runs only while it is on, except that jobs and routes are made at the start.
    connect: Callable[[Services, S], Awaitable[Connector]] | None = None
    """Makes its connector, in the API and the worker, again after each change of the settings.
    Its tools join the chat. An ``async close()`` of its own is called when it is turned off."""
    check: Callable[[Services, S], Awaitable[tuple[Health, str]]] | None = None
    """The "Test connection" button. Without it, ``connect`` makes a second connector to ask."""
    jobs: Callable[[Services], Mapping[str, IntegrationJob]] | None = None
    """By kind. While it is off they are neither queued nor started, and running ones are told to
    stop. A job reads its settings when it runs: ``services.integrations.settings(id, S)``."""
    router: Callable[[], APIRouter] | None = None
    """Its routes, under ``/api/v1``. Each names its role and then ``while_on(id)``."""
    feed: Callable[[Settings, S], Awaitable[MarketFeed]] | None = None
    """Live prices for the market process, in place of the made-up ones."""

    viewer_tools: tuple[str, ...] = ()
    """Its tools that a viewer may run. Any other needs a trader."""
    permissions: tuple[Permission, ...] = ()
    """A line for the Roles screen for each route of ``router`` that writes. Not for one that asks
    for ``OPERATOR``: no role opens it."""


class NoSettings(IntegrationSettings):
    """For an integration with nothing to set."""


AnySpec = IntegrationSpec[Any]
