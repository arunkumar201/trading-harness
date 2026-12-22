# harness-backtest

Replays a strategy on past NSE and BSE prices through the same paper account that paper trading
uses.

```python
from harness.market import SyntheticProvider
from harness.research import BacktestSpec
from harness_backtest import RankedStrategy, build_report, run_backtest

result = run_backtest(SyntheticProvider(), RankedStrategy(BacktestSpec(lookback=60)))
report = build_report(result)  # JSON-ready, with warnings
```

## Rules

- A strategy is asked after a session closes. Its orders go out in the next session, so nothing
  trades on the price that produced the signal. Fills are at that session's close, because the
  paper account works on daily closes.
- `TradingRun.step()` is the one code path. A paper trading job calls it once per new session.
- `check_lookahead()` scrambles the future and fails a strategy whose past decisions change.
- Charges are the NSE rates of the day (`charges.py`, `DatedPaperAccount`).
- Every order passes the paper account's risk checks. A refused order is counted in the report.
- A risk limit that engages the kill switch stays engaged, and the report says from which day.

## Not done yet

- Paper trading charges the dated rates only if it uses `DatedPaperAccount`. The API still builds a
  plain `PaperAccount`.
- Price bands are checked before an order is sent. Load the exchange's list with
  `PriceBands.from_csv`; without it every stock is assumed to have a 20% band.
- Splits and bonuses: holdings are not adjusted on the day; prices come pre-adjusted.
- The stock list is today's, so delisted companies are missing.
- BSE charge rates start at October 2024.

Run the tests with `uv run pytest packages/backtest`.
