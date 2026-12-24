"""Made-up world prices for an app that runs on made-up prices and has no WorldMonitor.

The news page and the research have sample headlines of their own, so there are none here.
"""

from __future__ import annotations

from harness_api.worldmonitor.normalise import Quote

SOURCE = "Sample world markets"
DETAIL = (
    "Made-up sample prices, and no world news. "
    "For real ones run scripts/worldmonitor.sh and restart."
)
NO_NEWS = "World news needs a WorldMonitor server. Whoever runs this server can connect one."

# With names that can't be taken for a real market.
QUOTES = [
    Quote(symbol=symbol, name=name, asset_class=kind, price=price, change_pct=change)
    for symbol, name, kind, price, change in (
        ("SMP-US", "Sample US index", "equity", 5120.4, 0.6),
        ("SMP-EU", "Sample Europe index", "equity", 2410.15, -0.3),
        ("SMP-JP", "Sample Japan index", "equity", 38110.0, 1.1),
        ("SMP-OIL", "Sample crude oil", "commodity", 71.35, -1.8),
        ("SMP-AU", "Sample gold", "commodity", 2650.2, 0.2),
        ("SMP-CU", "Sample copper", "commodity", 4.21, None),
        ("SMP-COIN", "Sample coin", "crypto", 60120.0, 2.4),
        ("SMP-GULF", "Sample Gulf index", "gulf", 11890.6, -0.1),
    )
]
