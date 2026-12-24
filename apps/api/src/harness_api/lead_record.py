"""How past leads did. Lists every lead; the results are not worked out yet."""

from __future__ import annotations

from collections.abc import Sequence

from harness.market import MarketDataProvider

from harness_api import schemas
from harness_api.leads import SavedDay

NEEDED = 100
"""With fewer finished leads the record is too short to judge the rules by."""


def record(
    days: Sequence[SavedDay], provider: MarketDataProvider, *, limit: int, offset: int
) -> schemas.LeadRecordView:
    """Newest first. Blocks: call it in a thread."""
    names = {i.symbol: i.name for i in provider.instruments()}
    rows = [
        schemas.LeadRecordRow(
            day=saved.list.day,
            instrument_id=lead.instrument_id,
            symbol=(symbol := lead.instrument_id.partition(":")[2]),
            name=names.get(symbol, ""),
            rank=lead.rank,
            rules=list(lead.rules),
            close=lead.close,
            invalid_below=lead.invalid_below,
            broken=None,
            results=[],
        )
        for saved in reversed(days)
        for lead in saved.list.leads
    ]
    return schemas.LeadRecordView(
        synthetic=provider.synthetic,
        needed=NEEDED,
        totals=[],
        rows=rows[offset : offset + limit],
        count=len(rows),
    )
