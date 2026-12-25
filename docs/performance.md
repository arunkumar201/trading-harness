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
- **Still there:** the account is written as one document of about 500 kB for each order. Finished orders in
  rows of their own would end that. It changes how money is stored, so it needs a plan for going back a version.

## What every request pays

`tests/load/overhead.py` asks a few addresses from 32 connections at once, as 20 signed-in people.

```bash
uv run --all-packages python tests/load/overhead.py --orders 1000              # a used account
uv run --all-packages python tests/load/overhead.py --orders 1000 --copies 2   # two copies of the API
```

24 December 2026, on the machine above, with 1,000 orders in the account and 300,000 audit rows of another
organisation. Other work ran on the machine, so the processor time of the API for one answer says the
most. Before is `2d2b56b`.

| Address | Processor ms, before | After | Answers a second, before | After |
|---|---|---|---|---|
| `/api/v1/session`: the login check | 5.5 | 2.6 | 90 | 190 |
| `/api/v1/preferences/workspace`: and one read | 8.7 | 3.7 | 58 | 132 |
| `/api/v1/tools` | 68.2 | 3.6 | 6 | 146 |
| `/api/v1/paper/account` | 39.5 | 6.0 | 10 | 77 |
| `/api/v1/paper/risk` | 30.7 | 6.0 | 12 | 61 |
| `/api/v1/paper/performance` | 41.1 | 4.8 | 9 | 70 |
| `/api/v1/paper/orders` | 42.7 | 8.6 | 13 | 66 |
| `/api/v1/audit` | 18.6 | 13.5 | 20 | 45 |

- The filter that keeps organisations apart is made once for each organisation, not for each query.
- The checks of the role no longer go through a thread. They only look at the caller.
- A pooled database connection is tested before use only after five seconds of rest, or when the driver
  knows that it was closed.
- People who look at the account at the same moment share one read. It always begins after each of them
  asked, so it has every order saved by then. Nothing is kept for later, and orders are never shared.
- Two indexes (migration 0150): one for an organisation's own audit rows, one for the equity curve.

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
