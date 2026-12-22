"""OpenQuant India broker abstraction, paper engine, and SEBI-2026 compliance."""

from __future__ import annotations

# Modified for trading-harness: live broker adapters are removed (see vendor/README.md).
from oq_broker.base import AsyncBroker, BrokerError, OrderRejected
from oq_broker.compliance import (
    AuditEntry,
    AuditLog,
    KillSwitch,
    KillSwitchTriggered,
    MaxLossBreached,
    StrategyRegistration,
    aggregate_pnl,
)
from oq_broker.journal import export_journal, fills_to_frame, orders_to_frame
from oq_broker.models import (
    Fill,
    Holding,
    Margin,
    Order,
    OrderRequest,
    OrderStatus,
    OrderType,
    Position,
    Product,
    Quote,
    Side,
    Validity,
)
from oq_broker.notifications import (
    DEFAULT_EVENTS,
    CallableNotifier,
    CompositeNotifier,
    NotificationBridge,
    Notifier,
    TelegramNotifier,
    WebhookNotifier,
    fill_summary,
    order_summary,
)
from oq_broker.paper import InstrumentSpec, PaperBroker, PaperConfig

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_EVENTS",
    "AsyncBroker",
    "AuditEntry",
    "AuditLog",
    "BrokerError",
    "CallableNotifier",
    "CompositeNotifier",
    "Fill",
    "Holding",
    "InstrumentSpec",
    "KillSwitch",
    "KillSwitchTriggered",
    "Margin",
    "MaxLossBreached",
    "NotificationBridge",
    "Notifier",
    "Order",
    "OrderRejected",
    "OrderRequest",
    "OrderStatus",
    "OrderType",
    "PaperBroker",
    "PaperConfig",
    "Position",
    "Product",
    "Quote",
    "Side",
    "StrategyRegistration",
    "TelegramNotifier",
    "Validity",
    "WebhookNotifier",
    "__version__",
    "aggregate_pnl",
    "export_journal",
    "fill_summary",
    "fills_to_frame",
    "order_summary",
    "orders_to_frame",
]
