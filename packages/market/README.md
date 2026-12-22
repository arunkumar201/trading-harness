# harness-market

NSE and BSE market data: providers, exchange calendar, bars, quality flags, history and the live
stream. It runs with no keys on sample data.

```bash
uv run --all-packages python -m harness_market --seconds 10        # sample stream
uv run --all-packages python -m harness_market --replay day.jsonl  # replay a recorded day
uv run --all-packages pytest packages/market
```

Outside market hours the sample stream pretends it is 10:00 on the last trading day
(`practice_clock`). Real feeds never do this.

## How it fits together

```
provider -> TickGate -> BarBuilder -> BarStore (Parquet) -> StoredHistory -> API, backtests
                  \-> LiveHub -> WebSocket, chat tools
```

| File | Job |
|---|---|
| `ids.py` | `NSE:RELIANCE` everywhere |
| `session.py` | Trading days and hours, closing auction, muhurat |
| `quality.py` | Rejects or flags each tick; lists missing bars |
| `bars.py` | Bars that close by exchange time; late ticks make corrections |
| `live.py` | Snapshot and deltas with bounded queues |
| `feed.py` | Runs a provider, reconnects, saves bars, reports health |
| `store.py` | Raw and adjusted, sample and real kept apart |
| `history.py` | `MarketDataProvider` over the store, with corporate actions applied |
| `providers/` | Sample, replay, and Vibe-Trading loaders |
| `connector.py` | `get_live_quote`, `get_intraday_bars` |

## Rules

- A tick outside a known session is rejected. A year with no holiday list is rejected too.
- From 3 August 2026, stocks in the closing auction stop continuous trading at 15:15 and get their
  closing price from the auction. Pass their ids as `TickGate(closing_auction=...)`. The list
  comes from the exchange's security file, which this package does not download yet.
- A closed bar only changes through a `correction` event with a higher `revision`.
- `day_volume` counts what this service saw, so it is short after a late start.
- A live run never builds a bar for a period that ended before it started.
- A source that adjusts its own past prices must be re-fetched whole after a split.
- `load_previous_closes` must be called again each day, or quotes carry no previous close.

## Joining the API (not wired yet)

```python
# sample data: clock = practice_clock(), passed to both SampleSource and MarketFeed
feed = MarketFeed(source, instruments, store=BarStore(data_dir, synthetic=source.synthetic))
asyncio.create_task(feed.run())
registry.register(LiveMarketConnector(feed))

# in a WebSocket route
await serve(feed.hub.subscribe(), websocket.send_text)

# daily history from stored bars
provider = StoredHistory(BarStore(data_dir, synthetic=False))
```

## Not built yet

- No provider for live ticks except sample and replay. A broker feed needs a chosen provider and keys.
- No Redis publish between processes and no PostgreSQL table for recent bars.
- The feed keeps today's bars in memory; after a restart, today's live view starts empty.
- The corporate action list has no `available_at`, only the ex-date.
- Stores of adjusted prices are not point in time, so don't backtest on them.
- Muhurat and budget sessions are listed only up to November 2026.
