"""Signing in, your own account, and the people who have one."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from starlette.datastructures import Headers
from starlette.responses import Response

from harness_api import schemas
from harness_api.auth import (
    CODE_PATH,
    COOKIE,
    IDLE_HEADER,
    SESSION_PATH,
    STEP_COOKIE,
    STEP_MINUTES,
    Access,
    Logins,
    Opened,
    device_of,
    session_cookie,
    step_cookie,
    two_step,
    wants_secure_cookie,
)
from harness_api.auth.account import public_id
from harness_api.auth.permissions import PERMISSIONS
from harness_api.auth.roles import caller_of, require_person, require_two_step_set_up
from harness_api.context import Caller, Role, TwoStepRule
from harness_api.db import UserRow
from harness_api.http import ApiError, json_response
from harness_api.routes import ADMIN, CONFLICT, FRESH, VIEWER, App, Id, api_dependencies, api_errors

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)
PERSON = Depends(require_person)
SET_UP = Depends(require_two_step_set_up)
_PREFIX = "/api/v1"


# --- session --------------------------------------------------------------------------------------


@api.get("/session", response_model=schemas.SessionView, tags=["session"])
async def session(app: App, request: Request) -> Response:
    access: Access = request.app.state.access
    headers, logins = request.headers, app.logins
    who: Caller | None = request.state.caller
    if who is not None and who.kind != "token":
        try:
            touch = IDLE_HEADER not in headers
            who = await access.identify(request.scope, headers, logins, touch=touch)
        except ApiError:  # not signed in, or the database is down and this login is new here
            who = None
    view = schemas.SessionView(
        required=await access.login_required(logins),
        authenticated=who is not None,
        role=who.role if who else None,
        name=who.user or None if who else None,
        next=who.step if who else None,
        operator=who is not None and who.operator,
        setup=await _setup(logins, who),
    )
    if who is not None and who.kind == "session":
        if (cookie := session_cookie(headers)) and (login := logins.known(cookie)):
            now = datetime.now(UTC)
            idle_end = min(login.expires_at, login.last_seen_at + logins.idle)
            view.seconds_left = max(0, int((login.expires_at - now).total_seconds()))
            view.idle_seconds_left = max(0, int((idle_end - now).total_seconds()))
            view.company = login.company
            view.organisation = schemas.OrganisationView(slug=login.slug, name=login.organisation)
    elif who is None and (step := step_cookie(headers)) and await logins.waiting_user(step):
        view.next = "code"
    return json_response(view)


async def _setup(logins: Logins, who: Caller | None) -> Literal["open", "closed"] | None:
    """Only the web app's first screen uses this. ``POST /users`` checks the caller itself."""
    if await logins.users.exist() is not False:
        return None
    if who is not None:
        return "open" if who.is_person and who.role is Role.ADMIN else None
    return None if logins.has_owner else "closed"


def set_cookie(response: Response, headers: Headers, name: str, value: str, seconds: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=seconds,
        path="/" if name == COOKIE else SESSION_PATH,
        httponly=True,
        samesite="strict",
        secure=wants_secure_cookie(headers),
    )


def drop_step_cookie(response: Response, headers: Headers) -> None:
    if step_cookie(headers) is not None:
        set_cookie(response, headers, STEP_COOKIE, "", 0)


def signed_in(app: App, request: Request, session_id: str) -> Response:
    response = Response(status_code=204)
    lifetime = int(app.logins.lifetime.total_seconds())
    set_cookie(response, request.headers, COOKIE, session_id, lifetime)
    drop_step_cookie(response, request.headers)
    return response


def after_first_step(app: App, request: Request, opened: Opened) -> Response:
    """Signed in, or with a ticket for the code of two-step sign-in."""
    if opened.session is not None:
        return signed_in(app, request, opened.session)
    response = json_response({"next": "code"}, 202)
    set_cookie(response, request.headers, STEP_COOKIE, opened.step or "", STEP_MINUTES * 60)
    return response


@api.post(
    "/session",
    status_code=204,
    responses=CONFLICT | {202: {"model": schemas.SecondStep}},
    tags=["session"],
)
async def log_in(app: App, request: Request, body: schemas.LoginRequest) -> Response:
    opened = await app.logins.login(
        body.password.get_secret_value(),
        device_of(request.scope, request.headers),
        session_cookie(request.headers),
        body.name,
        body.organisation,
    )
    return after_first_step(app, request, opened)


@api.post(CODE_PATH.removeprefix(_PREFIX), status_code=204, tags=["session"])
async def log_in_with_code(app: App, request: Request, body: schemas.CodeRequest) -> Response:
    device = device_of(request.scope, request.headers)
    code, headers = body.code.get_secret_value(), request.headers
    old = session_cookie(headers)
    return signed_in(
        app, request, await app.logins.second_step(code, step_cookie(headers), device, old)
    )


@api.delete("/session", status_code=204, tags=["session"])
async def log_out(app: App, request: Request) -> Response:
    if (cookie := session_cookie(request.headers)) is not None:
        await app.logins.logout(cookie)
    if (step := step_cookie(request.headers)) is not None:
        await app.logins.drop_step(step)
    response = Response(status_code=204)
    set_cookie(response, request.headers, COOKIE, "", 0)
    drop_step_cookie(response, request.headers)
    return response


# --- your own account -----------------------------------------------------------------------------


@api.get("/account", response_model=schemas.AccountView, tags=["account"], dependencies=[PERSON])
async def own_account(app: App, request: Request) -> Response:
    who = caller_of(request)
    user = await app.account.user(who)
    ours = await app.organisations.by_id(who.organisation_id)
    role = Role(user.role) if user else who.role
    return json_response(
        schemas.AccountView(
            kind="user" if user else "owner" if who.kind == "session" else "local",
            name=user.name if user else None,
            role=role,
            created_at=user.created_at if user else None,
            password_set_at=user.password_set_at if user else None,
            two_step=user is not None and two_step.enabled_now(user),
            two_step_required=bool(user and ours and app.logins.must_have_two_step(user, ours)),
            recovery_codes_left=await app.account.recovery_codes_left(who) if user else 0,
            email=user.email if user else None,
        )
    )


@api.post(
    "/account/password",
    status_code=204,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, SET_UP],
)
async def change_password(
    app: App, request: Request, body: schemas.PasswordChangeRequest
) -> Response:
    """Ends all of this person's sessions and opens a new one here."""
    session_id = await app.account.change_password(
        caller_of(request),
        body.current.get_secret_value(),
        body.new.get_secret_value(),
        device_of(request.scope, request.headers),
    )
    return signed_in(app, request, session_id)


@api.get(
    "/account/sessions",
    response_model=schemas.OwnSessionList,
    tags=["account"],
    dependencies=[PERSON, SET_UP],
)
async def own_sessions(app: App, request: Request) -> Response:
    who = caller_of(request)
    found = [
        schemas.OwnSession(
            id=public_id(row),
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            ends_at=min(row.expires_at, row.last_seen_at + app.logins.idle),
            client=row.client,
            agent=row.agent,
            current=row.id_hash.startswith(who.session),
        )
        for row in await app.account.sessions(who)
    ]
    return json_response(schemas.OwnSessionList(sessions=found))


@api.delete(
    "/account/sessions",
    response_model=schemas.EndedSessions,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, SET_UP],
)
async def end_other_sessions(app: App, request: Request) -> Response:
    """All but the one that asks."""
    return json_response({"ended": await app.account.end_others(caller_of(request))})


@api.delete(
    "/account/sessions/{session_id}",
    status_code=204,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, SET_UP],
)
async def end_session(app: App, request: Request, session_id: Id) -> Response:
    await app.account.end_session(caller_of(request), session_id)
    return Response(status_code=204)


@api.post(
    "/account/two-step",
    response_model=schemas.TwoStepSetup,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, FRESH],
)
async def begin_two_step(app: App, request: Request) -> Response:
    setup = await app.account.begin_two_step(caller_of(request))
    return json_response({"secret": setup.secret, "uri": setup.uri})


@api.post(
    "/account/two-step/confirm",
    response_model=schemas.RecoveryCodes,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON],
)
async def confirm_two_step(app: App, request: Request, body: schemas.CodeRequest) -> Response:
    client = device_of(request.scope, request.headers).client
    code = body.code.get_secret_value()
    codes = await app.account.confirm_two_step(caller_of(request), code, client)
    return json_response({"recovery_codes": codes})


@api.delete(
    "/account/two-step",
    status_code=204,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, SET_UP, FRESH],
)
async def end_two_step(app: App, request: Request) -> Response:
    await app.account.end_two_step(caller_of(request))
    return Response(status_code=204)


@api.post(
    "/account/recovery-codes",
    response_model=schemas.RecoveryCodes,
    responses=CONFLICT,
    tags=["account"],
    dependencies=[PERSON, SET_UP, FRESH],
)
async def new_recovery_codes(app: App, request: Request) -> Response:
    return json_response(
        {"recovery_codes": await app.account.new_recovery_codes(caller_of(request))}
    )


# --- people ---------------------------------------------------------------------------------------


@api.get(
    "/permissions", response_model=schemas.PermissionList, tags=["users"], dependencies=[VIEWER]
)
async def list_permissions() -> Response:
    """What each role may do."""
    found = [
        schemas.PermissionView(
            key=one.key,
            area=one.area,
            label=one.label,
            roles=[role for role in Role if role.covers(one.needs)],
            recent_login=one.recent_login,
        )
        for one in PERMISSIONS
    ]
    return json_response(schemas.PermissionList(permissions=found))


@api.get("/users", response_model=schemas.UserList, tags=["users"], dependencies=[ADMIN])
async def list_users(app: App) -> Response:
    users = await app.logins.users.all()
    counts = await app.logins.users.session_counts(datetime.now(UTC) - app.logins.idle)
    return json_response(
        schemas.UserList(users=[_user(user, counts.get(user.id, 0)) for user in users])
    )


@api.get(
    "/two-step-rule",
    response_model=schemas.TwoStepRuleView,
    tags=["users"],
    dependencies=[ADMIN],
)
async def two_step_rule(app: App) -> Response:
    return json_response(_rule(app, await app.two_step_rule.now()))


@api.put(
    "/two-step-rule",
    response_model=schemas.TwoStepRuleView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def set_two_step_rule(
    app: App, request: Request, body: schemas.TwoStepRuleRequest
) -> Response:
    """Counts at once, also for whoever is signed in."""
    return json_response(
        _rule(app, await app.two_step_rule.change(caller_of(request), body.company))
    )


def _rule(app: App, company: TwoStepRule) -> schemas.TwoStepRuleView:
    return schemas.TwoStepRuleView(server=app.two_step_rule.server, company=company)


@api.post(
    "/users",
    status_code=201,
    response_model=schemas.UserView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def add_user(app: App, body: schemas.NewUserRequest) -> Response:
    password = body.password.get_secret_value()
    user = await app.logins.users.add(
        body.name, body.role, password, temporary=body.temporary, email=body.email
    )
    return json_response(_user(user, 0), 201)


@api.patch(
    "/users/{name}",
    response_model=schemas.UserView,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def change_user(app: App, name: Id, body: schemas.UserChangeRequest) -> Response:
    before = await app.logins.users.find(name)
    email: dict[str, Any] = {"email": body.email} if "email" in body.model_fields_set else {}
    changed = await app.logins.users.change(
        name,
        role=body.role,
        password=body.password.get_secret_value() if body.password else None,
        temporary=body.temporary,
        disabled=body.disabled,
        **email,
    )
    if before is not None and before.email and before.email != changed.email:
        await app.tell_old_address(before.email, changed.name)
    return await _user_now(app, changed)


@api.delete(
    "/users/{name}",
    status_code=204,
    responses=CONFLICT,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def remove_user(app: App, name: Id) -> Response:
    await app.logins.users.remove(name)
    return Response(status_code=204)


@api.delete("/users/{name}/sessions", status_code=204, tags=["users"], dependencies=[ADMIN, FRESH])
async def sign_out_user(app: App, name: Id) -> Response:
    """Signs them out everywhere. They can sign in again."""
    await app.logins.users.sign_out(name)
    return Response(status_code=204)


@api.delete(
    "/users/{name}/two-step",
    response_model=schemas.UserView,
    tags=["users"],
    dependencies=[ADMIN, FRESH],
)
async def reset_two_step(app: App, name: Id) -> Response:
    """For someone who lost the phone and the recovery codes. Signs them out too."""
    return await _user_now(app, await app.logins.users.reset_two_step(name))


async def _user_now(app: App, user: UserRow) -> Response:
    counts = await app.logins.users.session_counts(datetime.now(UTC) - app.logins.idle)
    return json_response(_user(user, counts.get(user.id, 0)))


def _user(row: UserRow, sessions: int) -> schemas.UserView:
    return schemas.UserView(
        name=row.name,
        role=Role(row.role),
        created_at=row.created_at,
        disabled=row.disabled_at is not None,
        must_change_password=row.must_change_password,
        two_step=two_step.enabled_now(row),
        last_login_at=row.last_login_at,
        email=row.email,
        sessions=sessions,
    )
