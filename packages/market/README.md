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
| `reference.py` | Instrument master with dates: tick, lot, band, sector, renames |
| `providers/exchange_files.py` | NSE and BSE end-of-day files, every row checked |
| `testing.py` | The checks every daily source must pass |
| `history.py` | `MarketDataProvider` over the store, with corporate actions applied |
| `providers/` | Sample, replay, exchange files and Vibe-Trading loaders |
| `connector.py` | `get_live_quote`, `get_intraday_bars` |

## Rules

- A tick outside a known session is rejected. A year with no holiday list is rejected too.
- From 3 August 2026, stocks in the closing auction stop continuous trading at 15:15 and get their
  closing price from the auction. Pass their ids as `TickGate(closing_auction=...)`. The list
  comes from the exchange's security file, which this package does not download yet.
- A closed bar only changes through a `correction` event with a higher `revision`.
- `day_volume` counts what this service saw, so it is short after a late start.
- A live run never builds a bar for a period that ended before it started.
- A source that adjusts its own past prices must be re-fetched whole after a split, and new days
  are only added when they overlap the stored ones.
- The feed reports itself degraded when it is silent for 30 seconds in market hours, when recent
  prices are all refused, or when the year has no holiday list.
- `load_previous_closes` must be called again each day, or quotes carry no previous close.

## Daily files

```python
source = NseDailySource(http_fetch())  # check the exchange's terms of use first
backfill(source, BarStore(data_dir, synthetic=False), instruments, start, end)
source.reports  # per day: ok, closed or missing, and the rejected rows
```

A day that can't be read is reported as `failed` and the other days go on (if every day fails,
the error is raised). `absent` on a day's report names the wanted stocks its file did not hold.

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

## GitHub issues reserved for this branch

None is complete. The issues name `packages/reference` and `packages/marketdata`; the code here is
all in `packages/market`.

| Issue | Covered | What it does | What is missing |
|---|---|---|---|
| #61 Calendar | Part | 2026 holidays and special sessions with sources, closing auction, unknown years refused | A data file per exchange and year, checked 2020 to 2025 lists, 2027, BSE's own circulars, settlement holidays, `add_sessions`, the list of differences from the copied calendar |
| #62 Instrument master | Most | Dated records, lookup by symbol, ISIN and day, renames, delisting, list import, CSV, used by the tick gate | A real instrument list, the separate package the issue names, Parquet |
| #63 Corporate actions | Small part | Applies the copied float adjustment up to the newest day asked for, with an actions hash | Event types, `available_at`, exact fractions, holdings |
| #64 Daily file adapters | Most | NSE (both layouts) and BSE readers, row checks, missing or closed, file hash, contract checks | Never run against the exchanges, terms of use unchecked, BSE address unverified, no schedule |
| #65 History store | Part | Parquet with `decimal(18,4)`, UTC, atomic writes, a dataset hash | Manifest, reading an old version, `verify`, the read timing for 10 years |
| #67 Live prices | Part | Latest prices, newest wins for a slow reader, reconnect, sample and replay | Redis between processes, a sequence on each quote, drop and timing metrics, a property test |
| #68 Bars | Part | Bars by exchange time, one interval at a time, late ticks make corrections, replay test | 15m and 1h built from 1m, 1d, old values in a correction, volume from day volume |
| #69 Price quality | Part | Stale after 15 s, jump over 20%, future ticks, sample flag | Stale limit per stock, circuit band, `OK`/`SUSPECT` values, feed health events |
