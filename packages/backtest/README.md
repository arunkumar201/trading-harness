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
- A risk limit that engages the kill switch stays engaged, and the report says from which day.

## Not done yet

- The account charges its own fixed rates. `charges.py` has the dated table, and the account needs
  a hook to use it.
- Price bands are checked before an order is sent. Load the exchange's list with
  `PriceBands.from_csv`; without it every stock is assumed to have a 20% band.
- Splits and bonuses: holdings are not adjusted on the day; prices come pre-adjusted.
- The stock list is today's, so delisted companies are missing.
- BSE charge rates start at October 2024.

Run the tests with `uv run pytest packages/backtest`.
