"""The trace id and the spans that the trace viewer shows.

The id lives in ``Caller``, so logs, events and the audit log can't disagree about it. Without a
viewer (``OTEL_EXPORTER_OTLP_ENDPOINT``) no spans are made, and the id still goes everywhere.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
from opentelemetry.trace import INVALID_SPAN, NoOpTracer, Span, Status, StatusCode, Tracer

from harness_api.context import acting_as, caller

_VALID = re.compile(r"[A-Za-z0-9._-]{8,64}")
_OTEL_ID = re.compile(r"[0-9a-f]{32}")
_EXPORT_SECONDS = 3  # a viewer that is gone must not hold up a stop


def trace_id() -> str:
    """The id of the current trace, or "" outside one."""
    return caller().trace_id


def otel_trace_id(text: str) -> int:
    """Our own ids as they are. Any other, such as a caller's X-Request-ID, by its hash."""
    if not _OTEL_ID.fullmatch(text) or not int(text, 16):
        text = hashlib.sha256(text.encode()).hexdigest()[:32]
    return int(text, 16)


class _CurrentId(RandomIdGenerator):
    """The first span of each process joins the trace by its id: events carry no span id."""

    def generate_trace_id(self) -> int:
        return otel_trace_id(trace_id())


_tracer: Tracer = NoOpTracer()
_provider: TracerProvider | None = None


def configure_tracing(process: str, endpoint: str | None) -> None:
    """Send spans to ``endpoint``, or make none."""
    use_processor(
        process,
        BatchSpanProcessor(
            OTLPSpanExporter(f"{endpoint.rstrip('/')}/v1/traces", timeout=_EXPORT_SECONDS)
        )
        if endpoint
        else None,
    )


def use_processor(process: str, processor: SpanProcessor | None) -> None:
    global _tracer, _provider  # one per process, as for the logs
    if _provider is not None:
        _provider.shutdown()  # at the end of the process it does this by itself
    _tracer, _provider = NoOpTracer(), None
    if processor is None:
        return
    # Not OpenTelemetry's global one: AI libraries would add spans to that, with prompts in them.
    _provider = TracerProvider(
        resource=Resource({"service.name": process}), id_generator=_CurrentId()
    )
    _provider.add_span_processor(processor)
    _tracer = _provider.get_tracer("harness_api")


@contextmanager
def traced(name: str, given: str = "", *, record: bool = True) -> Iterator[Span]:
    """Do the work inside under the trace id ``given``, or a new one if it isn't usable.

    ``record`` is whether the viewer shows it. A span is seen by people, so give it no symbol,
    amount or text from outside.
    """
    own = given if _VALID.fullmatch(given) else uuid.uuid4().hex
    with acting_as(replace(caller(), trace_id=own)):
        if not record:
            yield INVALID_SPAN
            return
        # Without the error's text and stack: either can quote a secret. The log masks them.
        with _tracer.start_as_current_span(
            name,
            attributes={"trace_id": own},
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                yield span
            except Exception as error:
                span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                raise
