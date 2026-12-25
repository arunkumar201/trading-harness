# Speed of the price and order paths

How long a price takes from its arrival to the browser, and an order from the request to the answer.
Every figure here was measured with one command, on the machine named below.

```bash
uv run --all-packages python tests/load/run.py                            # the full load, 10 minutes
uv run --all-packages python tests/load/run.py --seconds 30 --scale 0.1   # a quick look
uv run --all-packages python tests/load/run.py --repeat 2                 # and compare the runs
uv run --all-packages python tests/load/run.py --out result.json          # with commit, machine and settings
uv run --all-packages python tests/load/run.py --old-orders 1000          # in an account with a past
uv run --all-packages python tests/load/orders.py                         # one order, without HTTP
uv run --all-packages python tests/load/engine.py                         # the analysis of 5,000 stocks
```

It needs `redis-server` and PostgreSQL, but no key and no Docker. It starts its own copies in a
temporary folder and stops them at the end. Prices are made up, and orders are paper orders.

## What is measured

Four processes run on one machine and read one clock: the app's own `market`, `core` and API, and a
process that plays 50 browsers and places orders. The app's code is not changed. The tool puts a time
stamp around the functions where a price or an order goes to the next step (`tests/load/parts.py`).

| Step | From | To |
|---|---|---|
| feed | tick received | newest price in `market`'s table |
| send | in the table | message handed to Redis |
| redis | handed to Redis | in the API's table |
| stream | in the API's table | server-sent event made |
| browser | event made | read and parsed by the client |
| risk | the risk checks of one order in `core`, in memory | |
| core | order taken by `core` | saved and answered |
| order | request sent to the API | answer read |

**Dropped** counts prices that were refused, lost, or replaced by a newer one while they waited.
Replacing is meant: only the newest price of a stock matters. A replaced price is not timed.

## Results

24 December 2026, four virtual processors of an Intel Xeon at 2.30 GHz, 15.7 GB of memory, Linux 6.18,
Python 3.13.18, Redis 7.0.15, PostgreSQL 16.16. **Other work ran on the machine the whole time** (57 to
100% busy), so compare "before" with "after" and don't read a figure as the best this app can do. Before is
commit `7ca2a67`. Milliseconds at p99, and two runs where there are two figures.

500 stocks, 2,000 ticks a second, 50 browsers with 50 stocks each, 4 orders a second, 60 seconds:

| Step | Target | Before | After | Longest, before | Longest, after |
|---|---|---|---|---|---|
| **tick received to another process** | 20 | 67.5, 63.6 | 13.8, 11.9: met | 365 | 57 |
| **tick received to the browser** | 100 | 134.7, 126.2 | 60.2, 57.0: met | 491 | 103 |
| **risk decision in memory** | 2 | 0.09, 0.10 | 0.09, 0.10: met | | |
| **order request to saved and answered** | 50 | 80.9, 137.4 | 60.2, 78.1: **missed** | 345 | 533 |

One of the 480 orders after the change took 533 ms, 516 of them in `core`, and one was
refused. The longest of the 480 before took 345 ms, with one refused too. Why is not known.

An order in an account that holds 1,000 finished ones, the most it keeps:

| | Before | After |
|---|---|---|
| Through HTTP, a tenth of the ticks, p50 and p99 (`--scale 0.1 --orders 4 --old-orders 1000`) | 62.7 and 103.3, 50.5 and 125.6 | 35.8 and 50.8 |
| Without HTTP, p50 (`tests/load/orders.py`) | 33.6, 37.8 | 17.7, 24.6 |
| The same with no old order, p50 | 13.8, 11.5 | 14.0, 16.3 |

5,000 stocks and 10,000 ticks a second, 40 seconds. This is above what the app was built for:

| Step, p99 | Target | Before | After |
|---|---|---|---|
| tick received to another process | 20 | 1,568 | 122: **missed** |
| tick received to the browser | 100 | 1,768 | 235: **missed** |
| order request to saved and answered | 50 | 2,034 | 336: **missed** |

After these runs the reader stopped reading known prices again out of the full table, which comes every two
seconds. That is not in the figures.

The technical analysis of 5,000 stocks in one process (`tests/load/engine.py`):

| | |
|---|---|
| Start-up | 30 to 35 s |
| Taking in a price | 3.4 µs at p50, so 10,000 a second take 4% of one processor |
| One reading | 35 µs at p50 |
| Every reading made new for a scan | 347 ms at p50, against a proposed target of 250: **missed** |
| A page of a scan made in the last second | 2 ms |

### A planted delay

With `--plant redis=50 --plant core=50` at the small load, the median goes up by those 50 ms at redis and at
core, and only there. Send goes up too, because `market` waits for Redis before it sends the next message.
`tests/load/test_load.py` checks this.

## What took the time, and what changed

- **Prices waited on purpose.** `market` sent at most one message each 50 ms and each stream one event each
  50 ms. It is now 5 ms (`_TOGETHER` in `market/channel.py`) and 20 ms (`quotes.py`). After a
  quiet moment both send at once, as before. The figures above are from when a stream waited 33 ms. That kept a
  price in the API for more than three times the stored p95 of that step, so it was shortened. The full load has
  not been measured again on a quiet machine.
- **Python looked for garbage in all that was loaded.** With 500 stocks that stopped the API for 0.2 to 0.4
  seconds each time, and with 5,000 for over a second. Every process now tells Python once it has started that
  what it loaded stays (`settle` in `runtime.py`).
- **An order got slower as finished orders piled up.** `core` rebuilt up to 1,000 of them for each order. It
  now remembers the finished ones (`FinishedOrders` in `harness/paper.py`), which can't change any more. The
  saved account, its rules and its limits are the same: a test runs random orders both ways and compares every
  answer, event and saved state. PostgreSQL also packs the account with `lz4`.
- **Each order wrote all finished ones again,** about 500 kB. They now have rows of their own, and the saved
  account only names them (`harness_api/core/document.py`, which also says how to go back a version). See below.

### Finished orders in rows of their own

25 December 2026, four virtual processors, PostgreSQL 16, with little else running. Before is commit `395eb40c`. Milliseconds
without HTTP (`tests/load/orders.py`), the median of eight runs of 100 orders each, before and after in turn:

| The account holds | Before, p50 and p95 | After, p50 and p95 |
|---|---|---|
| no finished order | 20.5 and 22.5 | 20.1 and 22.0 |
| 1,000 cancelled and refused ones | 28.6 and 33.0 | 21.9 and 23.6 |
| **how many times as long** | 1.40 and 1.47 | **1.09 and 1.07**, target 1.2: met |

The single runs were 1.01 to 1.22 times as long at p50, and 1.35 to 1.49 before.

**1,000 filled orders are still above 1.2,** because of the ledger and not of the orders. It keeps its last 250
entries in full and the ids of all older fills in the account. With those an order took 1.27 times as long as with
one filled order, and 1.57 times before. With 1,000 fills on one day, which the ledger all keeps until the
next session, it was 2.2 times. The way the ledger is kept was left as it is.

## Rust: not yet

The rule is to write a part in Rust only when tuned Python misses its target and that calculation takes at
least half of the time. No part passes:

- **Indicators.** A full scan misses its target, but averages, RSI, MACD and the score are 9 of the 30 µs of a
  reading. The rest builds the answer that is sent, which Python can do with less.
- **Live prices.** At 5,000 stocks the API and `market` use 69% and 63% of a processor. Reading and writing
  messages takes it, and there is Python work left to save.
- **Orders.** The database takes most of the time. Risk decisions take 0.1 ms.

## What this does not say

- Prices reach the browser as server-sent events. The app has no WebSocket for them, so the WebSocket
  target is held against the event stream.
- `core` takes no live prices yet. "Visible in `core`" is measured in the API, which reads the same
  Redis channel.
- The event bus on Redis Streams is not measured on its own. No price or order waits for it.
- Everything ran on one machine, without Docker, nginx, a real network or a real browser. The clients
  share the four processors with the app.
- Orders are market orders for one share. Each is cancelled right after, so the account holds no
  position. Cancels are not timed as a step.

## Frames in the browser

How long the page takes from one frame to the next while prices move. `apps/web/tests/frames.spec.ts`
measures it in headless Chromium, at the end of `scripts/test.sh e2e` or alone:

```bash
pnpm --dir apps/web exec playwright test --project speed --no-deps
```

A watchlist of 500 stocks gets 2,000 changes a second, in an event each 50 ms, for 20 seconds. The window is
3,000 pixels high, so that at least 100 rows are on screen. The test fails when the load wasn't there or a
row doesn't end on the newest price. It prints the frame times and fails on none of them, because machines
differ too much. The target is that 95% of frames take under 32 ms.

Three runs on 25 December 2026, with 112 rows on screen, on an Apple M2 (8 processors, macOS 27.2.1):

| | p50 | p95 | p99 | Longest | Under 32 ms |
|---|---|---|---|---|---|
| Prices still | 16.7 ms | 18.4 to 18.6 ms | 18.6 to 28.0 ms | 51 ms | 99.7 to 100% |
| Prices moving | 16.6 to 16.9 ms | 20.5 to 25.2 ms | 24.1 to 31.0 ms | 61 ms | 99.1 to 99.8% |

**The computer was busy:** its load average was 14.6 to 16.2 on 8 processors, from other programs. The
target was met all the same, but these are not fair figures. **Repeat the measurement on a quiet computer.**

An earlier version of the page missed the target on 24 December 2026, on a machine with four virtual
processors and no graphics card: p95 was 42 to 49 ms with prices moving, at a load average of 2.5 to 2.8.
The flash of a price that moved took most of the time there. That machine has not measured this version.

## In CI

The `speed` job in `.github/workflows/ci.yml` runs the planted delay test, then 30 seconds at a tenth
of the load. It fails when p95 of a step is over three times that of the first run in
`tests/load/baseline.json` and more than 2 ms above it. Shared runners vary, so a smaller change passes.
The baseline is from the machine above, not from a GitHub runner, so a failure of this job does not stop a
merge yet. After a change that is meant to move
the figures, store a new one:

```bash
uv run --all-packages python tests/load/run.py --seconds 30 --scale 0.1 --repeat 2 \
  --out tests/load/baseline.json
```
