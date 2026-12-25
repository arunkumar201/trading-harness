"""Every error code the API can send, and the status it comes with.

``ApiError`` takes only these codes, and the OpenAPI file lists them from here.
"""

from __future__ import annotations

from typing import Literal, get_args

ErrorCode = Literal[
    "account_off",
    "conflict",
    "core_unavailable",
    "draft_changed",
    "draft_dismissed",
    "draft_expired",
    "error",
    "forbidden",
    "fresh_login_required",
    "integration_off",
    "internal_error",
    "invalid_request",
    "login_off",
    "method_not_allowed",
    "no_prices",
    "no_prices_loaded",
    "not_found",
    "not_writer",
    "outcome_unknown",
    "payload_too_large",
    "plan_limit",
    "step_required",
    "tool_error",
    "too_many_requests",
    "unauthorized",
    "unavailable",
    "unknown_symbol",
    "wrong_code",
    "wrong_password",
]
ERROR_CODES: frozenset[str] = frozenset(get_args(ErrorCode))

# What each code means, by status. Shown in the OpenAPI file.
MEANINGS: dict[int, dict[ErrorCode, str]] = {
    400: {
        "tool_error": "it can't be done, and the message says why",
        "invalid_request": "the body can't be read",
        "no_prices_loaded": "no daily prices are stored yet, and the message says the next step",
    },
    401: {
        "unauthorized": "log in or send a valid token",
        "wrong_code": "the code isn't right, or was used already",
        "wrong_password": "the name or the password isn't right",
    },
    403: {
        "account_off": "an admin turned this account off, or its temporary password ran out",
        "forbidden": "the role is too low, or the request came from another site",
        "plan_limit": "the plan has no room for it, or the trial is over. The message says which",
        "fresh_login_required": "log in again, then repeat it",
        "step_required": "finish signing in first: `next` in the session says what is missing",
    },
    404: {
        "not_found": "there is nothing with that id",
        "unknown_symbol": "there is no such stock",
        "no_prices": "the stock is listed, and no price of it is stored",
    },
    409: {
        "conflict": "it doesn't fit how things are now, and the message says why",
        "draft_changed": "the draft is not the order that was shown. Nothing was placed",
        "integration_off": "an admin has not turned this integration on, or it isn't set up",
        "login_off": "there is no password to log in with",
    },
    410: {
        "draft_dismissed": "the draft was dismissed",
        "draft_expired": "the draft is too old",
    },
    413: {"payload_too_large": "the body is too large"},
    422: {"invalid_request": "a field is missing or wrong"},
    429: {"too_many_requests": "wait as long as Retry-After says"},
    500: {"internal_error": "a fault on our side"},
    503: {
        "unavailable": "the database or the company's sign-in can't be reached. Nothing was "
        "changed",
        "core_unavailable": "the core process can't be reached. Nothing was changed. Reads work",
        "not_writer": "the core process doesn't own the account now. Nothing was changed",
        "outcome_unknown": "it may or may not have happened. Read the account before a repeat",
    },
}


def describe(status: int) -> str:
    return "\n".join(f"- `{code}`: {meaning}" for code, meaning in MEANINGS[status].items())
