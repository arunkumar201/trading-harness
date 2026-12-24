"""Invitation links, and what an operator does: the organisations on this server.

An operator makes, names and suspends organisations, and sets their plans and limits. No route here
reads a chat, an order, a user or any other record of one: what an operator learns is numbers, such
as how many people it has and how much of its plan it uses.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from starlette.responses import Response

from harness_api import schemas
from harness_api.audit import actor_of, read_page
from harness_api.auth import client_key
from harness_api.auth.invitations import Made, Offer
from harness_api.auth.roles import require_operator
from harness_api.context import PLATFORM, Caller, Role, acting_as, caller
from harness_api.db import OrganisationRow
from harness_api.http import json_response
from harness_api.organisations import no_such
from harness_api.routes import (
    ADMIN,
    CONFLICT,
    FRESH,
    VIEWER,
    App,
    Id,
    api_dependencies,
    api_errors,
)

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)
# Any role of their own organisation will do: being an operator is no step above admin.
OPERATOR = [VIEWER, Depends(require_operator)]


def _link(made: Made) -> Response:
    """The only answer that ever holds the secret."""
    return json_response(
        schemas.NewLink(
            id=made.id,
            secret=made.secret,
            expires_at=made.expires_at,
            sent_to=made.sent_to,
            mail_failed=made.mail_failed,
        ),
        201,
    )


# --- links, for the admin of an organisation ------------------------------------------------------


@api.get(
    "/invitations", response_model=schemas.InvitationList, tags=["users"], dependencies=[ADMIN]
)
async def invitations(app: App) -> Response:
    """The links that still work. Their secrets can't be shown again."""
    found = [
        schemas.InvitationView(
            id=row.id,
            role=Role(row.role) if row.role else None,
            user=name,
            created_at=row.created_at,
            expires_at=row.expires_at,
            email=row.email,
        )
        for row, name in await app.invitations.waiting()
    ]
    return json_response(schemas.InvitationList(invitations=found))


@api.post(
    "/invitations",
    status_code=201,
    response_model=schemas.NewLink,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def invite(app: App, body: schemas.InviteRequest) -> Response:
    """A link for one new person of this role. It works once, for 72 hours.

    With an address, on a server that sends e-mail, it goes there and isn't shown here."""
    return _link(await app.invitations.invite(body.role, body.email))


@api.delete(
    "/invitations/{invitation_id}", status_code=204, tags=["users"], dependencies=[ADMIN, FRESH]
)
async def withdraw_invitation(app: App, invitation_id: Id) -> Response:
    await app.invitations.withdraw(invitation_id)
    return Response(status_code=204)


@api.post(
    "/users/{name}/link",
    status_code=201,
    response_model=schemas.NewLink,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def password_link(app: App, name: Id) -> Response:
    """A link with which this person chooses a new password. The old one works until then.

    It goes to their address if they have one and the server sends e-mail, else it is shown."""
    return _link(await app.invitations.reset(name))


# --- links, for whoever has one -------------------------------------------------------------------


def _offer(offer: Offer) -> Response:
    return json_response(
        schemas.OfferView(
            organisation=schemas.OrganisationView(slug=offer.slug, name=offer.organisation),
            role=offer.role,
            user=offer.user,
        )
    )


@api.post("/join/look", response_model=schemas.OfferView, tags=["session"])
async def look_at_link(app: App, request: Request, body: schemas.LinkRequest) -> Response:
    """What the link is for. A POST, so that its secret is in no address."""
    client = client_key(request.scope)
    return _offer(await app.invitations.look(body.secret.get_secret_value(), client))


@api.post("/join", response_model=schemas.OfferView, responses=CONFLICT, tags=["session"])
async def accept_link(app: App, request: Request, body: schemas.JoinRequest) -> Response:
    """Makes the account, or sets the new password. Then sign in at the organisation's address."""
    password = body.password.get_secret_value()
    client = client_key(request.scope)
    offer = await app.invitations.accept(
        body.secret.get_secret_value(), body.name, password, client
    )
    return _offer(offer)


# --- the operator ---------------------------------------------------------------------------------


def _organisation(row: OrganisationRow, people: int | None = None) -> schemas.CustomerView:
    return schemas.CustomerView(
        slug=row.slug,
        name=row.name,
        created_at=row.created_at,
        suspended=row.suspended_at is not None,
        closed_at=row.closed_at,
        people=people,
    )


@api.get(
    "/platform/organisations",
    response_model=schemas.CustomerList,
    tags=["platform"],
    dependencies=OPERATOR,
)
async def organisations(app: App) -> Response:
    found = [_organisation(row, people) for row, people in await app.organisations.all()]
    return json_response(
        schemas.CustomerList(organisations=found, why_no_more=await app.organisations.why_no_more())
    )


@api.post(
    "/platform/organisations",
    status_code=201,
    response_model=schemas.CustomerView,
    responses=CONFLICT,
    tags=["platform"],
    dependencies=[*OPERATOR, FRESH],
)
async def add_organisation(app: App, body: schemas.NewCustomerRequest) -> Response:
    """It is empty. Its first admin comes in with the link of the next route."""
    return json_response(_organisation(await app.organisations.add(body.slug, body.name), 0), 201)


@api.patch(
    "/platform/organisations/{slug}",
    response_model=schemas.CustomerView,
    responses=CONFLICT,
    tags=["platform"],
    dependencies=[*OPERATOR, FRESH],
)
async def change_organisation(app: App, slug: Id, body: schemas.CustomerChangeRequest) -> Response:
    row = await app.organisations.change(
        slug, name=body.name, suspended=body.suspended, closed=body.closed
    )
    app.logins.forget()  # nobody goes on with a remembered login of a suspended one
    return json_response(_organisation(row))


@api.post(
    "/platform/organisations/{slug}/invitation",
    status_code=201,
    response_model=schemas.NewLink,
    tags=["platform"],
    dependencies=[*OPERATOR, FRESH],
)
async def invite_admin(app: App, slug: Id) -> Response:
    """A link for an admin of this organisation: the first one, or when none can get in any more.

    Check who asks before you send it. It shows in the organisation's own activity log.
    """
    row = await app.organisations.by_slug(slug)
    if row is None:
        raise no_such()
    with acting_as(replace(caller(), organisation_id=row.id)):
        return _link(await app.invitations.invite(Role.ADMIN))


async def _of(app: App, slug: str) -> Caller:
    """The operator, working on this one organisation."""
    row = await app.organisations.by_slug(slug)
    if row is None:
        raise no_such()
    return replace(caller(), organisation_id=row.id)


@api.get(
    "/platform/organisations/{slug}/plan",
    response_model=schemas.BillingView,
    tags=["platform"],
    dependencies=OPERATOR,
)
async def customer_plan(app: App, slug: Id) -> Response:
    """The plan of a customer, its limits, and the numbers of what is used. Nothing of what is in
    them."""
    with acting_as(await _of(app, slug)):
        return json_response(await app.billing.view())


@api.put(
    "/platform/organisations/{slug}/plan",
    response_model=schemas.BillingView,
    responses=CONFLICT,
    tags=["platform"],
    dependencies=[*OPERATOR, FRESH],
)
async def set_customer_plan(app: App, slug: Id, body: schemas.CustomerPlanRequest) -> Response:
    """Sets the plan, limits of the customer's own, or both. It shows in the platform's activity and
    in the customer's own log. Nothing that is there goes: what is over a limit only can't grow."""
    who = await _of(app, slug)
    await app.organisations.note_plan(slug, body.model_dump(mode="json", exclude_none=False))
    with acting_as(who):
        await app.billing.set_for_customer(body.plan, body.limits)
        return json_response(await app.billing.view())


@api.get(
    "/platform/activity",
    response_model=schemas.PlatformActivity,
    tags=["platform"],
    dependencies=OPERATOR,
)
async def platform_activity(
    app: App, before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None
) -> Response:
    """What was done to the organisations as such. What happens inside one isn't here."""
    with acting_as(replace(caller(), organisation_id=PLATFORM)):
        rows, following = await read_page(app.sessions, before=before, limit=100)
    entries = [
        schemas.PlatformEntry(
            seq=row.seq, at=row.at, actor=actor_of(row), action=row.action, organisation=row.target
        )
        for row in rows
    ]
    return json_response(schemas.PlatformActivity(entries=entries, next=following))
