# harness-market

NSE and BSE market data: providers, exchange calendar, bars, quality flags, history and the live
stream. It runs with no keys on sample data.

```bash
uv run --all-packages python -m harness_market --seconds 10        # sample stream
uv run --all-packages python -m harness_market --replay day.jsonl  # replay a recorded day
uv run --all-packages pytest packages/market
```

One recorded sample day is in `packages/harness/src/harness/sample/recorded_day/ticks.jsonl`, with its
planted faults listed beside it in `faults.txt`. Pass it to `--replay` or to `ReplaySource`.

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
| `session.py` | Trading days and hours, closing auction, muhurat, settlement days |
| `harness/data/calendar/` in `packages/harness` | One file per exchange and year, naming the circulars it came from |
| `harness/data/calendar_us/` in `packages/harness` | The same for NYSE (2026, 2027) and Nasdaq (2026), with days that close early. Add Nasdaq 2027 once it is published |
| `quality.py` | Rejects or flags each tick; lists missing bars |
| `bars.py` | Bars that close by exchange time; late ticks make corrections |
| `live.py` | Snapshot and deltas with bounded queues. `harness_api.market` passes it on to other processes |
| `feed.py` | Runs a provider, reconnects, saves bars, reports health |
| `store.py` | Raw and adjusted, sample and real kept apart; every write is a new dataset version |
| `manifest.py` | Lists each version's files with their hashes, for `BarStore.verify()` |
| `corporate_actions.py` | Splits, bonuses and dividends as events; prices adjusted for what was known |
| `reference.py` | Instrument master with dates: tick, lot, band, sector, renames |
| `indices.py` | Who was in an index on a day, as known at a moment, and how complete that list is |
| `asof.py` | Prices, instruments, actions and index members as known at one moment |
| `exchange_rates/` | Rates with source and time as known at a moment, made-up USD/INR ones, and amounts and totals across currencies |
| `list_files.py` | NSE and BSE list files into the master, every row checked |
| `providers/exchange_files.py` | NSE and BSE end-of-day files, every row checked |
| `real_data.py` | `names` beside the collected prices, and `check` (with `price_check.py`): see `docs/real-data.md` |
| `company_accounts/` | Sales, profit, debt and cash of a company as known at one moment, with made-up sample accounts |
| `testing.py` | The checks every daily source and every live tick source must pass |
| `history.py` | `MarketDataProvider` over the store, with corporate actions applied |
| `providers/` | Sample, replay, exchange files and Vibe-Trading loaders |
| `announcements.py` | What companies told NSE, from the files of `oq sync-announcements`, as known at a moment |
| `connector.py` | `get_live_quote`, `get_intraday_bars`, `get_company_announcements` |

## Rules

- A tick outside a known session is rejected. A year with no holiday list is rejected too.
- A made-up tick from a real source is rejected, and the reverse.
- When a live source's stream ends or fails, every price of a market that isn't shut is `stale` at once,
  until a newer price of that stock comes.
- From 3 August 2026, stocks in the closing auction stop continuous trading at 15:15 and get their
  closing price from the auction. Pass their ids as `TickGate(closing_auction=...)`. The list
  comes from the exchange's security file, which this package does not download yet.
- A closed bar only changes through a `correction` event with a higher `revision`.
- `day_volume` is the provider's figure where it sends one, else what this service saw.
- A quote is `ok`, `stale`, `suspect` or `simulated`. The stale limit is three times the stock's
  usual gap, from 15 to 60 seconds. It is 60 seconds until the stock has shown ten gaps that day.
  Suspect means outside the circuit band, a jump of ten usual moves (at least 1%) that no second
  price confirms, or a time ahead of ours.
- A daily bar built from minutes is marked `derived`; the exchange's daily file replaces it.
- Read a fixed `store.dataset_version("1d")` (or `StoredHistory(version=...)`) to repeat a result.
- A live run never builds a bar for a period that ended before it started.
- A source that adjusts its own past prices must be re-fetched whole after a split, and new days
  are only added when they overlap the stored ones.
- The feed reports itself degraded when it is silent for 30 seconds in market hours, when recent
  prices are all refused, or when the year has no holiday list.
- `load_previous_closes` must be called again each day, or quotes carry no previous close. Pass
  the day's corporate `actions` with it, or a split stock looks outside its circuit band.

## Daily files

```python
source = NseDailySource(http_fetch())  # check the exchange's terms of use first
backfill(source, BarStore(data_dir, synthetic=False), instruments, start, end)
source.reports  # per day: ok, closed or missing, and the rejected rows
```

A day that can't be read is reported as `failed` and the other days go on (if every day fails,
the error is raised). `absent` on a day's report names the wanted stocks its file did not hold.

## List files

Nothing is downloaded: save the day's files yourself (check the exchange's terms first).

```python
master = InstrumentMaster.from_csv("master.csv")  # InstrumentMaster([]) the first time
listing = nse_listing(security_gz, sec_list_csv, day)  # NSE_CM_security_*.csv.gz, sec_list.csv
master = listing.apply_to(master)
master = bse_listing(bse_security_csv, day).apply_to(master)  # BSE_EQ_SCRIP_*.csv
master.to_csv("master.csv")
listing.rejected  # rows that could not be read; those stocks stay as they were
```

The app reads `master.csv` for paper orders when `INSTRUMENTS_FILE` names it. Its NSE rows count.

No real file has been read yet, and BSE's header has not been seen at all. No sector comes from
these files, and no circuit band from BSE's.

## What was known on a day

```python
view = AsOfView(at, prices=store, instruments=master.versions, actions=actions, indices=history)
view.bars([InstrumentId("NSE:INFY")])  # a price corrected after `at` shows its old value
view.index_members("NIFTY 100", day)  # members, coverage, first covered day, sources
IndexHistory.from_csv("members.csv", "spans.csv")
```

- `members.csv` has one row per stay of a stock in an index: `index, instrument, valid_from,
  valid_to, available_at, source, withdrawn`. Correct a row by adding one with a later
  `available_at`. `valid_to` is the last day in the index.
- `spans.csv` (`index, first, last, source`) says for which days `members.csv` has everyone. On
  those days the coverage is `complete`. Elsewhere it is `partial`, or `none` with no member known.
- A bar's first stored value counts as known when its day ended, even if it was loaded years later.
  A changed value counts from when it was stored. Corrections stored before versions had a time
  count from the next write.
- An instrument record without `available_at` counts from the start of its `valid_from` day.
- No index history comes with this package. The terms of niftyindices.com (read on 23 December
  2026) don't allow copying its lists without written permission.

## The list of shares

`listings.py` reads the real list of NSE and BSE shares. `download_list("NSE")` gets Upstox's public instrument file,
and `read_list` takes a file saved by hand: the same Upstox files, NSE's `EQUITY_L.csv` and `SME_EQUITY_L.csv`
(`merge` joins the two), or BSE's `BSE_EQ_SCRIP_*.csv`. Only shares are kept, SME shares too. `app_symbols` names
them as the app does: `INFY` on NSE, `BSE:INFY` on BSE, and `BSE:<scrip code>` where the ticker is missing, repeated
or not allowed. `write_names` puts `names.csv` beside the prices, which `StoredHistory` reads through `ListNames` to
fill a blank name or ISIN. It never writes `instruments.csv`, which paper orders may read. No real file has been
read yet, so try `--dry-run` of the sync first. Check the terms of use of the source before you download.

## Joining the API

With `MARKET_PROVIDER=bhavcopy` the API, the worker and `core` read `StoredHistory` over the store that
the worker fills, with the splits and bonuses of `actions/NSE.csv` beside it (`harness_api/prices.py`).
That file can be corrected by hand. Prices that `oq sync` saved come over once with
`python -m harness_market --import-openquant ~/.openquant --out data/market`.

Real live prices are wired too, though no provider exists yet. A `TickSource` with `synthetic = False` comes
in as the `feed` of an integration (`apps/api/src/harness_api/integrations/catalogue/`) that names its key in
`env`. With that key, `MARKET_PROVIDER=bhavcopy` and `REDIS_URL`, the market process streams it and the API
reads it. The source must raise when its connection dies, also when it dies without a word (a ping with a
time limit): only then are the prices marked old at once and the connection made again.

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
- `StoredHistory` still adjusts with the older float code, not `corporate_actions.py`.
- Stores of adjusted prices are not point in time, so don't backtest on them.
- The 29 October 2027 muhurat hours are not announced, so that day reads as shut. Add them to
  both 2027 calendar files when the exchanges publish them.
- `harness.calendar`, which paper trading and monitoring use, reads the same files and knows no
  settlement days.

## GitHub issues reserved for this branch

None is complete. The issues name `packages/reference` and `packages/marketdata`; the code here is
all in `packages/market`.

| Issue | Covered | What it does | What is missing |
|---|---|---|---|
| #61 Calendar | Most | NSE files for 2022 to 2027 and BSE files for 2025 to 2027 with circular numbers, special sessions, settlement days (not NSE 2022 or BSE 2025), `add_sessions` | 2027 muhurat hours, 2020 and 2021, BSE 2022 to 2024; a person should compare the circulars once |
| #62 Instrument master | Most | Dated records, lookup by symbol, ISIN and day, renames, delisting, NSE and BSE list files, CSV, used by the tick gate | Never run on a real file, no sectors, no BSE bands, Parquet |
| #63 Corporate actions | Most | Split, bonus and cash dividend as events, exact fractions, known-at time, holdings | Rights, merger and symbol change raise an error; not yet used by `StoredHistory` |
| #64 Daily file adapters | Most | NSE (both layouts) and BSE readers, row checks, missing or closed, file hash, contract checks | Never run against the exchanges, terms of use unchecked, BSE address unverified |
| #65 History store | Most | Versions, old versions readable, `verify`, crash safety | `read()` of 10 years for 500 stocks takes about 15 s (`read_table` under 1 s); old versions are never cleaned up |
| #67 Live prices | Most | Numbered quotes with quality, newest wins for a slow reader, drop and timing figures | Redis between processes (needs the four processes of #39) |
| #68 Bars | Most | 1m live; 5m, 15m, 1h and daily from them; corrections with old values; volume from day volume | A recorded day from #36 to compare with |
| #69 Price quality | Most | Stale limit per stock, circuit band, jump and time checks, `feed.stale` and `feed.recovered`; no false flag on the sample day | Limits are untested on real market days |
