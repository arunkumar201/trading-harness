# Speed of the price and order paths

How long a price takes from its arrival to the browser, and an order from the request to the answer.
Every figure here was measured with one command, on the machine named below.

```bash
uv run --all-packages python tests/load/run.py                            # the full load, 10 minutes
uv run --all-packages python tests/load/run.py --seconds 30 --scale 0.1   # a quick look
uv run --all-packages python tests/load/run.py --repeat 2                 # and compare the runs
uv run --all-packages python tests/load/run.py --out result.json          # with commit, machine and settings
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

Full load: 500 stocks, 2,000 ticks a second, 50 browsers with 50 stocks each and 2 orders a second,
for 10 minutes. Commit `b0aea9e3`, on 23 December 2026. Four virtual processors of an Intel Xeon at
2.10 GHz, 15.7 GB of memory, Linux 6.18, Python 3.13.18, Redis 7.0.15, PostgreSQL 16.16. Milliseconds,
from the second of two runs.

| Step | p50 | p95 | p99 | Target for p99 | Dropped |
|---|---|---|---|---|---|
| feed | 0.06 | 0.13 | 0.16 | | 0 of 1,200,003 |
| send | 26.52 | 52.08 | 53.66 | | 119,614 |
| redis | 4.75 | 10.62 | 16.99 | | 0 |
| stream | 35.79 | 66.20 | 72.44 | | 126,926 |
| browser | 5.98 | 13.91 | 19.25 | | 0 |
| **tick received to another process** | 32.23 | 55.58 | 63.61 | 20: **missed** | |
| **tick received to the browser** | 74.65 | 117.07 | 133.32 | 100: **missed** | |
| **risk decision in memory** | 0.06 | 0.10 | 0.12 | 2: met | |
| core | 32.23 | 46.89 | 57.27 | | |
| **order request to saved and answered** | 44.83 | 68.56 | 95.37 | 50: **missed** | 0 of 1,200 |

`market` used 29% of one processor, the API 32% and `core` 9%. The generator was 3.8 ms late at p99,
which is not in the figures.

At a tenth of the ticks and browsers for 30 seconds (`tests/load/baseline.json`), a price reached the
browser in 62.35 ms at p99 and an order took 34.91 ms. Both meet their targets.

### Two runs

At p95 the two full runs differ by 6% from tick to browser, but by 25% at redis and core, 22% at
browser and 30% for an order. Other programs ran on this shared machine: it was 40% busy in the first
run and 31% in the second. A third run, in which the machine was 24% busy, is within 10% of the second
at every step. A profiler was attached to it for two minutes.

At the small load every step is within 12%, except stream: 7.41 and 5.12 ms. Its p50 (1.1 ms) and
p99 (12.0 and 11.3 ms) agree. Its p95 lies on the jump between them, so a few more slow prices move it.
The tool says so by itself, and it says "not explained" when it finds no reason.

### A planted delay

With `--plant redis=50 --plant core=50` at the small load, the median went from 1.36 to 52.60 ms at
redis and from 18.22 to 68.56 ms at core. Stream and browser moved by under 0.5 ms. Send went from 26 to
51 ms, because `market` waits for Redis before it sends the next message. `tests/load/test_load.py`
checks this.

## What takes the time

- **Prices wait on purpose.** `market` sends at most one message each 0.05 seconds
  (`_TOGETHER` in `market/channel.py`), and each stream one event each 0.05 seconds (`_TOGETHER` in
  `quotes.py`). Send and stream together are most of the way to the browser. The first of the two
  waits alone is above the 20 ms target, at any load.
- **An order gets slower as finished orders pile up.** `core` reads and writes the whole account for
  each order, and the account keeps its last 1,000 orders. In the third run it held
  281 orders (147 kB) after two minutes and 1,000 (521 kB) after eight. The API's median answer to an
  order took 26 ms in the first minute and 46 ms in the eighth. Rebuilding and writing the account
  (`PaperService._work`) went from 5% to 19% of the samples in a profile of `core`, most of it in
  `Order.from_state` and `Order.to_state`.
- **No part needs another language by this measurement.** Waits that the code asks for, and work that
  repeats for old orders, cost the time. No process used more than 36% of one processor.

Nothing was made faster here. Each point above can be an issue of its own.

## What this does not say

- Prices reach the browser as server-sent events. The app has no WebSocket for them, so the WebSocket
  target is held against the event stream.
- `core` takes no live prices yet. "Visible in `core`" is measured in the API, which reads the same
  Redis channel.
- The event bus on Redis Streams is not measured: it needs Redis 8.2 and no price or order uses it.
- Everything ran on one machine, without Docker, nginx, a real network or a real browser. The clients
  share the four processors with the app.
- Orders are market orders for one share. Each is cancelled right after, so the account holds no
  position. Cancels are not timed as a step.

## Frames in the browser

How long the page takes from one frame to the next while prices move. `apps/web/tests/speed/frames.spec.ts`
measures it in Chromium, at the end of `scripts/test.sh e2e` or alone:

```bash
pnpm --dir apps/web exec playwright test --project speed --no-deps
```

A watchlist of 500 stocks gets exactly 2,000 changes a second, in an event each 50 ms, for 20 seconds. The
window is 3,000 pixels high, so that at least 100 rows are on screen. The test fails when the load wasn't
there or a row doesn't end on the newest price. It prints the frame times and fails on none of them,
because machines differ too much.

Three runs on 24 December 2026, with 112 rows on screen. Four virtual processors and **no graphics card**, so
the processors also painted every pixel, and other programs ran beside it (load average 2.5 to 2.8):

| | p50 | p95 | p99 | Longest | Under 32 ms |
|---|---|---|---|---|---|
| Prices still | 16.7 ms | 16.8 to 16.9 ms | 21.9 to 26.1 ms | 41 ms | 99.7% |
| Prices moving | 23.5 to 27.6 ms | 42.2 to 48.9 ms | 50.7 to 57.2 ms | 89 ms | 63 to 81% |

The target of issue #71, 95% of frames under 32 ms, is **missed** on this machine. It has not been
measured on a computer with a graphics card.

The flash of a price that moved takes most of the time, not the app's own code: scripts ran for under 3 of
the 20 seconds. With reduced motion, which turns the flash off, p95 was 27.0 ms and 97.8% of frames were
under 32 ms, on the same machine at a load average of 6.1. In a window of 1440 by 900, with 28 of the 500 rows on
screen, p95 was 18.9 and 19.9 ms in two runs (load average 2.2 and 3.4).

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
