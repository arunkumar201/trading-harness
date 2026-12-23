"""Events: what happened, as facts one process tells another.

New code uses :class:`EventEnvelope` with a payload from :mod:`harness.events.catalogue`, and reads
what arrives with :func:`parse`. The paper account still stores the older :class:`DomainEvent`.
``docs/events/README.md`` has the rules, with a schema and an example of every event.
"""

from harness.events.catalogue import EVENTS, UnknownEventError, envelope_type, parse
from harness.events.envelope import EventEnvelope, Payload, Producer
from harness.events.paper import DomainEvent, EventType, stable_id

__all__ = [
    "EVENTS",
    "DomainEvent",
    "EventEnvelope",
    "EventType",
    "Payload",
    "Producer",
    "UnknownEventError",
    "envelope_type",
    "parse",
    "stable_id",
]
