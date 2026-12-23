"""One trace id in the logs, the events and the trace viewer, through every process.

``traced`` starts or continues a trace, and everything logged inside it carries the id::

    with traced("tick"):  # a new trace
        event = EventEnvelope[QuoteUpdated](trace_id=trace_id(), ...)

    with traced("book order", event.trace_id):  # goes on with the sender's trace
        log.info("order_booked")

The HTTP layer, the bus consumer and the research worker already do this for their work.
"""

from harness_api.telemetry.logs import configure_logging
from harness_api.telemetry.trace import configure_tracing, trace_id, traced

__all__ = ["configure_logging", "configure_tracing", "trace_id", "traced"]
