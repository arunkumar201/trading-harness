"""Prometheus metrics. Each service owns its registry, so tests and workers never share counts."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

_LATENCY_BUCKETS = (
    0.000025, 0.00005, 0.0001, 0.00025, 0.0005, 0.001, 0.0025, 0.005, 0.01, 0.05, 0.25, 1,
)  # fmt: skip


class Metrics:
    def __init__(self) -> None:
        r = self.registry = CollectorRegistry()
        self.quotes = Counter(
            "monitoring_quotes_total", "Quotes seen, by gate result", ["result"], registry=r
        )
        self.events = Counter(
            "monitoring_events_total", "Market events seen, by result", ["result"], registry=r
        )
        self.firings = Counter(
            "monitoring_alert_firings_total", "Alerts fired, by rule kind", ["kind"], registry=r
        )
        self.quote_seconds = Histogram(
            "monitoring_quote_processing_seconds",
            "Time to process one quote against all of its rules",
            buckets=_LATENCY_BUCKETS,
            registry=r,
        )
        self.storage_errors = Counter(
            "monitoring_storage_errors_total",
            "Alert writes that failed and will be tried again",
            registry=r,
        )
        self.active_rules = Gauge("monitoring_active_rules", "Rules in the engine", registry=r)
        self.deliveries = Counter(
            "monitoring_deliveries_total",
            "Notification delivery attempts, by channel and result",
            ["channel", "result"],
            registry=r,
        )
        self.forecasts = Counter(
            "monitoring_forecasts_recorded_total", "Forecasts saved", ["decision"], registry=r
        )
        self.outcomes = Counter(
            "monitoring_outcomes_total", "Forecast outcomes saved", ["status"], registry=r
        )
        self.thesis_changes = Counter(
            "monitoring_thesis_changes_total", "Thesis changes saved", ["status"], registry=r
        )

    def render(self) -> bytes:
        """Prometheus text format."""
        return generate_latest(self.registry)
