"""Links an event to the stocks it can affect. It explains; it never orders or predicts."""

from harness_research.mapping.exposures import Exposure, load_exposures
from harness_research.mapping.impacts import Event, EventImpact, map_events

__all__ = ["Event", "EventImpact", "Exposure", "load_exposures", "map_events"]
