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

- A strategy is asked after a session closes. The paper account fills an order only at a later
  close, so nothing trades on the price that produced the signal.
- When something has to be sold, the buys go a session later, once the sales have brought in cash.
- `TradingRun.step()` is the one code path. A paper trading job calls it once per new session.
- `check_lookahead()` scrambles future prices and volumes and fails a strategy whose past decisions
  change.
- Charges are the NSE rates of the day, and dated price bands hold back fills at a circuit limit
  (`DatedPaperAccount`). Load the exchange's list with `PriceBands.from_csv`; without it every stock
  is assumed to have a 20% band.
- Every order passes the paper account's risk checks. A refused or cancelled order is counted in the
  report.
- A risk limit that engages the kill switch stays engaged, and the report says from which day.

## Not done yet

- Paper trading charges the dated rates only if it uses `DatedPaperAccount`. The API still builds a
  plain `PaperAccount`.
- Fills are at the close, not the next open, because the paper account works on daily closes.
- The stock list is today's, so delisted companies are missing.
- BSE charge rates start at October 2024.

Run the tests with `uv run pytest packages/backtest`.
