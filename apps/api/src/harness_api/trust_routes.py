"""The guide to the first steps, the status page, and a person's right to their own data."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from starlette.responses import Response

from harness_api import schemas
from harness_api.auth import COOKIE, wants_secure_cookie
from harness_api.auth.roles import check_role, require_person
from harness_api.closure import close_account
from harness_api.context import Role
from harness_api.http import json_response
from harness_api.routes import (
    ADMIN,
    CONFLICT,
    FRESH,
    VIEWER,
    App,
    Who,
    api_dependencies,
    api_errors,
    trading_now,
)
from harness_api.status_page import status_view

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)
PERSON = Depends(require_person)
_ZIP: dict[int | str, dict[str, Any]] = {
    200: {"content": {"application/zip": {}}, "description": "A ZIP file of JSON files."}
}


@api.get("/status", response_model=schemas.StatusView, tags=["services"], dependencies=[VIEWER])
async def status(app: App) -> Response:
    """Each part of the app and the age of its data, in plain words."""
    return json_response(await status_view(app, await trading_now(app)))


@api.get("/guide", response_model=schemas.GuideView, tags=["guide"], dependencies=[VIEWER])
async def guide(app: App, who: Who) -> Response:
    """The first steps of the caller, each with whether it is done."""
    return json_response(await app.guide.view(who))


@api.post("/guide", response_model=schemas.GuideView, tags=["guide"], dependencies=[VIEWER])
async def hide_guide(app: App, who: Who, body: schemas.GuideRequest) -> Response:
    """Close the guide, or bring it back. It counts on every computer of this person."""
    await app.guide.hide(who, body.hidden)
    return json_response(await app.guide.view(who))


@api.post(
    "/account/export",
    responses=_ZIP,
    response_class=Response,
    tags=["account"],
    dependencies=[PERSON, FRESH],
)
async def export_own_data(app: App, who: Who, body: schemas.ExportRequest) -> Response:
    """What the app holds about the caller, without secrets. A POST, because it is put on record."""
    check_role(who, Role.VIEWER)  # not while a temporary password still has to be changed
    return await app.exports.own(who)


@api.post(
    "/account/close",
    status_code=204,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, FRESH],
)
async def close_own_account(
    app: App, request: Request, who: Who, body: schemas.CloseAccountRequest
) -> Response:
    """For good. Private work goes with it. Paper orders and the activity log stay."""
    check_role(who, Role.VIEWER)
    await close_account(app.logins.users, who, body.name)
    response = Response(status_code=204)
    secure = wants_secure_cookie(request.headers)
    response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=secure)
    return response


@api.post(
    "/admin/export",
    responses=_ZIP,
    response_class=Response,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def export_organisation(app: App, who: Who, body: schemas.ExportRequest) -> Response:
    """What everyone in the caller's organisation shares, with its activity log. No secrets and
    nobody's private work."""
    return await app.exports.everything(who)
