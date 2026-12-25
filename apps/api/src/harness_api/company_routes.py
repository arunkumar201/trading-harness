"""What a company sets for itself: its own sign-in provider, its country and its home market.

The link for a forgotten password is here too, as the other way in without a password.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Query, Request
from starlette.datastructures import Headers
from starlette.requests import cookie_parser
from starlette.responses import Response

from harness_api import schemas
from harness_api.account_routes import after_first_step, set_cookie
from harness_api.auth import (
    COMPANY_DONE_PATH,
    COMPANY_PATH,
    FORGOT_PATH,
    WAYS_PATH,
    client_key,
    device_of,
    session_cookie,
)
from harness_api.auth.company import STEP_MINUTES, Wanted
from harness_api.context import Role
from harness_api.core.company import PaperSettings
from harness_api.db import CompanyLoginRow
from harness_api.http import json_response
from harness_api.organisations import CURRENCY_LOCKED, CompanySettings, home_markets
from harness_api.routes import (
    ADMIN,
    CONFLICT,
    FRESH,
    VIEWER,
    App,
    api_dependencies,
    api_errors,
)
from harness_api.tenancy import current_organisation

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)
_PREFIX = "/api/v1"
TICKET = "harness_company_step"


@api.get(WAYS_PATH.removeprefix(_PREFIX), response_model=schemas.SignInWays, tags=["session"])
async def sign_in_ways(
    app: App, organisation: Annotated[str | None, Query(max_length=64)] = None
) -> Response:
    """For the sign-in page. An organisation that doesn't exist has none of its own."""
    label = await app.company.label(organisation)
    return json_response(schemas.SignInWays(forgot_password=app.mail.on, company=label))


@api.post(FORGOT_PATH.removeprefix(_PREFIX), status_code=204, responses=CONFLICT, tags=["session"])
async def forgot_password(app: App, request: Request, body: schemas.ForgotRequest) -> Response:
    """Sends a link if there is such an account with an address. The answer is always the same."""
    await app.invitations.forgot(body.who, body.organisation, client_key(request.scope))
    return Response(status_code=204)


@api.post(
    COMPANY_PATH.removeprefix(_PREFIX), response_model=schemas.CompanyAddress, tags=["session"]
)
async def start_company_sign_in(
    app: App, request: Request, body: schemas.CompanyStartRequest
) -> Response:
    await app.limits.company_sign_in(client_key(request.scope))
    url, ticket = await app.company.start(body.organisation, again=body.again)
    response = json_response(schemas.CompanyAddress(url=url))
    set_cookie(response, request.headers, TICKET, ticket, STEP_MINUTES * 60)
    return response


@api.post(
    COMPANY_DONE_PATH.removeprefix(_PREFIX),
    status_code=204,
    responses=CONFLICT | {202: {"model": schemas.SecondStep}},
    tags=["session"],
)
async def finish_company_sign_in(
    app: App, request: Request, body: schemas.CompanyFinishRequest
) -> Response:
    """With what the provider sent back. Our own page sends it, so the cookies stay strict."""
    headers = request.headers
    opened = await app.company.finish(
        _ticket(headers),
        slug=body.organisation,
        code=body.code.get_secret_value(),
        state=body.state.get_secret_value(),
        issuer=body.iss,
        device=device_of(request.scope, headers),
        old_id=session_cookie(headers),
    )
    response = after_first_step(app, request, opened)
    set_cookie(response, headers, TICKET, "", 0)
    return response


def _ticket(headers: Headers) -> str | None:
    return cookie_parser(headers.get("cookie", "")).get(TICKET) or None


# --- the admin ------------------------------------------------------------------------------------


@api.get(
    "/company-sign-in",
    response_model=schemas.CompanyLoginView,
    tags=["users"],
    dependencies=[ADMIN],
)
async def company_sign_in(app: App) -> Response:
    return json_response(await _view(app, await app.company.ours()))


@api.post(
    "/company-sign-in",
    response_model=schemas.CompanyLoginView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def set_company_sign_in(app: App, body: schemas.CompanyLoginRequest) -> Response:
    """Asks the provider for its description, and refuses an address that has none."""
    wanted = Wanted(
        issuer=body.issuer,
        client_id=body.client_id,
        secret=body.client_secret.get_secret_value() if body.client_secret else None,
        label=body.label,
        domains=list(dict.fromkeys(body.domains)),
        new_role=Role(body.new_role) if body.new_role else None,
        enabled=body.enabled,
    )
    return json_response(await _view(app, await app.company.save(wanted)))


@api.delete("/company-sign-in", status_code=204, tags=["users"], dependencies=[ADMIN, FRESH])
async def remove_company_sign_in(app: App) -> Response:
    await app.company.remove()
    return Response(status_code=204)


async def _view(app: App, row: CompanyLoginRow | None) -> schemas.CompanyLoginView:
    ours = await app.organisations.by_id(current_organisation())
    return schemas.CompanyLoginView(
        available=app.company.on,
        redirect_uri=app.company.redirect_uri(ours.slug) if app.company.on and ours else None,
        settings=schemas.CompanyLoginSettings(
            issuer=row.issuer,
            client_id=row.client_id,
            has_secret=row.sealed_secret is not None,
            label=row.label,
            domains=row.domains,
            new_role=Role(row.new_role) if row.new_role else None,
            enabled=row.enabled,
            changed_at=row.changed_at,
        )
        if row is not None
        else None,
    )


# --- where the company is -------------------------------------------------------------------------


@api.get(
    "/company-settings",
    response_model=schemas.CompanySettingsView,
    tags=["users"],
    dependencies=[VIEWER],
)
async def company_settings(app: App) -> Response:
    """The country, home market, currency and time zone of the caller's organisation."""
    return json_response(await _settings(app))


@api.post(
    "/company-settings",
    response_model=schemas.CompanySettingsView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def set_company_settings(app: App, body: schemas.CompanySettingsRequest) -> Response:
    await app.organisations.set_settings(CompanySettings(**body.model_dump()))
    return json_response(await _settings(app))


@api.get(
    "/company-settings/paper-accounts",
    response_model=schemas.PaperAccountsView,
    tags=["users"],
    dependencies=[VIEWER],
)
async def paper_accounts(app: App) -> Response:
    """Whether everyone shares one account, and what all accounts together may do."""
    return json_response(await _paper_accounts(app))


@api.post(
    "/company-settings/paper-accounts",
    response_model=schemas.PaperAccountsView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def set_paper_accounts(app: App, body: schemas.PaperAccountsRequest) -> Response:
    """Nobody's account is changed by this. With accounts of their own, traders start with new ones,
    and the shared one stays for whoever has none."""
    await app.papers.choose(PaperSettings(**body.model_dump()))
    return json_response(await _paper_accounts(app))


@api.get(
    "/company-settings/us-shares",
    response_model=schemas.UsSharesView,
    tags=["users"],
    dependencies=[VIEWER],
)
async def us_shares(app: App) -> Response:
    """Whether the organisation practises with made-up US shares beside the Indian ones."""
    return json_response(schemas.UsSharesView(**asdict(await app.us.settings())))


@api.post(
    "/company-settings/us-shares",
    response_model=schemas.UsSharesView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def set_us_shares(app: App, body: schemas.UsSharesRequest) -> Response:
    """Each account gets its first dollars when it is used next. Switched off, waiting US orders are
    cancelled, and US shares stay where they are until the market is on again."""
    await app.us.switch(body.on, app.audit)
    return json_response(schemas.UsSharesView(**asdict(await app.us.settings())))


async def _paper_accounts(app: App) -> schemas.PaperAccountsView:
    return schemas.PaperAccountsView(**asdict(await app.papers.company.settings()))


async def _settings(app: App) -> schemas.CompanySettingsView:
    settings, has_traded = await app.organisations.settings()
    return schemas.CompanySettingsView(
        **asdict(settings),
        currency_locked=CURRENCY_LOCKED if has_traded else None,
        markets=[
            schemas.MarketChoice(
                code=market.code,
                name=market.name,
                country=market.country,
                currency=market.currency,
                time_zone=market.time_zone.key,
            )
            for market in home_markets()
        ],
    )
