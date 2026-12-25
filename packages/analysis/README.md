# harness-analysis

Real-time technical analysis of NSE and BSE shares. It reads prices from the market data
service (`harness_market`), keeps one analysis per stock up to date, and offers it to the chat
and the web app. It uses no AI model and it never places or drafts an order.

Based on [daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis) (MIT).
Two pure modules are copied into `vendor/daily-stock-analysis`; its scoring rules are ported to
English in `score.py` and `daily.py`.

## What "real-time" means here

| What | When it changes |
|---|---|
| Price, day change, high, low, VWAP, volume | Every price update |
| Score, signal, trend, averages, MACD, RSI, support, resistance | Every price update, with today's unfinished candle included |
| 5-minute averages (EMA 9 and 21) | When a 5-minute slot ends |
| Events (new signal, 20-day breakout, 20-day average crossed, unusual volume) | When a 1-minute slot ends |
| Candlestick patterns | Once a day, from finished days only |
| What a listener receives | The newest analysis of each changed stock, gathered for 20 ms |

Measured on a 4-core cloud machine, 500 stocks, 2,000 price updates a second, one listener to
all of them, including turning the result into JSON:

| Measure | p50 | p99 |
|---|---|---|
| Taking one price update | 6 µs | 53 µs |
| Working out one stock's analysis | 45 to 72 µs | 115 to 190 µs |
| Price update to listener | 32 ms | 84 to 103 ms |

The network between the app and a browser is not included. At the first price of a day, each
stock's history is prepared once: about 1 second for all 500.

## Tools and routes

| Tool | Chat command | Gives |
|---|---|---|
| `get_live_analysis` | `/analyze SYMBOL` | One stock in full |
| `scan_live_analysis` | `/scan` | Watched stocks ranked by score |
| `get_analysis_events` | | Recent changes |

`GET /api/v1/analysis/scan` gives every stock's reading, filtered, sorted and paged. The table behind it is
made at most once a second. `GET /api/v1/analysis/stream?symbols=A,B` pushes changes as server-sent events.

An operator can turn all of this off under Integrations. `get_quote` and prices stay.

## The score

0 to 100: trend 30, distance from the 5-day average 20, volume 15, support 10, MACD 15, RSI 10.
The signal is the score's band, held back when the trend disagrees. The bands keep their original names in the
data (`strong_buy`), and people read neutral words (`SIGNAL_WORDS`), such as "strong up reading". It describes past prices.
It is not a forecast or advice, and nobody has tested whether acting on it makes money.

## Daily leads

`harness_analysis.leads` picks up to 10 stocks worth a look after a session, with reasons and what speaks against each.
Two rules: a close over the 20-day high with twice the usual volume, and a company announcement with twice the usual
volume and a rising price. Thin stocks and unexplained jumps are left out. Test the rules on past prices with:

```bash
uv run --all-packages python -m harness_analysis.leads --data synthetic   # or bhavcopy, --start, --end
```

On sample prices the report proves nothing. The API saves the list each evening (`worker/jobs/leads.py`).

## Honest limits

- There is no real live price provider yet. With made-up data the app runs a sample feed; with
  real daily history the analysis covers the last finished day.
- If the service starts after 09:15, today's volume is not compared with usual, and VWAP and the
  day's high and low count only from then.
- Comparing volume at the same time of day needs five whole days of recorded one-minute bars.
  Nothing records them yet, so during a session the volume points are left out and the other
  85 points are scaled to 100.
- Figures are floating point. They are research readings, not money in an order or a ledger.
- Events are kept in memory and are not notifications. Alerts belong to `packages/monitoring`.

## Run the tests

```bash
cd packages/analysis && uv run --all-packages pytest
```
