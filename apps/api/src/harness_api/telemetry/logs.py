"""JSON logs. Each line carries the process and the trace id, and secrets are masked."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Any

import orjson
import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

from harness_api.context import FIRST_ORGANISATION, caller

# scripts/trace.sh sorts the lines as text, so the time comes first.
_FIRST = ("ts", "level", "event", "process", "trace_id")
_SECRET_KEYS = ("authorization", "cookie", "apikey", "password", "token", "secret")


def _is_secret(key: object) -> bool:
    """Also X-Api-Key, refresh_token and so on, but not a count such as ``tokens``."""
    return re.sub(r"[^a-z]", "", str(key).lower()).endswith(_SECRET_KEYS)


def _mask(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "***")
        return value
    if isinstance(value, dict):
        return {k: "***" if _is_secret(k) else _mask(v, secrets) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_mask(v, secrets) for v in value]
    return value


def _masker(secrets: tuple[str, ...]) -> Processor:
    def processor(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
        masked: EventDict = _mask(dict(event), secrets)
        return masked

    return processor


def _add_where(process: str) -> Processor:
    def processor(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
        event.setdefault("process", process)
        if trace_id := caller().trace_id:
            event.setdefault("trace_id", trace_id)
        # Without one it is the first organisation, which most installations never add to.
        if (organisation := caller().organisation_id) != FIRST_ORGANISATION:
            event.setdefault("organisation", organisation)
        first = {key: event.pop(key) for key in _FIRST if key in event}
        return {**first, **event}

    return processor


def configure_logging(level: str, secrets: Iterable[str], process: str) -> None:
    masked = tuple(sorted({s for s in secrets if len(s) >= 6}, key=len, reverse=True))

    def dumps(value: Any, **_: Any) -> str:
        # An object such as an exception becomes text only here, so its text is masked here.
        return orjson.dumps(value, default=lambda v: _mask(str(v), masked)).decode()

    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
        structlog.processors.format_exc_info,
        _add_where(process),
        _masker(masked),
    ]
    structlog.configure(
        processors=[*shared, structlog.processors.JSONRenderer(serializer=dumps)],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
    handler = logging.StreamHandler()
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            # The packages use plain logging, so name the details they may add to a line.
            foreign_pre_chain=[
                structlog.stdlib.ExtraAdder(allow={"run", "status", "tool"}),
                *shared,
            ],
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.JSONRenderer(serializer=dumps),
            ],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # The request middleware already logs each request once; httpx would log upstream URLs, and
    # aiosqlite every value of a query, password hashes included.
    for name in ("uvicorn.access", "httpx", "httpcore", "alembic", "urllib3", "aiosqlite"):
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
