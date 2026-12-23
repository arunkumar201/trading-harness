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
- A new decision replaces the run's orders that are still waiting. Sales go first. A buy the account
  can take now goes with them; the others wait until no sale is waiting.
- `TradingRun.step()` is the one code path. A paper trading job calls it once per new session.
- A paper job that restarts saves `account.to_state()` and `run.to_state()` together after each step
  and loads both before the next one (`DatedPaperAccount.from_state`, then `run.restore`). Set the
  price bands again after loading.
- A run's orders are marked with a strategy id and sent no faster than the account's limit per
  second. In paper trading the account pauses the strategy after its limit of automatic fills, until
  a person calls `resume_strategy`. A backtest doesn't apply that limit and says so in its report.
- `check_lookahead()` scrambles future prices and volumes and fails a strategy whose past decisions
  change, including one that reads the original source. Data a strategy took before the check
  started is not caught.
- Charges are the NSE rates of the day, and dated price bands hold back fills at a circuit limit
  (`DatedPaperAccount`). Load the exchange's list with `PriceBands.from_csv`; without it every stock
  is assumed to have a 20% band.
- `run_backtest(..., universe=IndexUniverse("NIFTY 100", history))` gives the strategy only the
  members of each day, as known at that day's close (`harness_market.IndexHistory` holds them). Days
  with no known list use every stock, and the report says so. It also counts members without prices.
- Every order passes the paper account's risk checks. A refused or cancelled order is counted in the
  report.
- A risk limit that engages the kill switch stays engaged, and the report says from which day.

## Not done yet

- Paper trading charges the dated rates only if it uses `DatedPaperAccount`. The API still builds a
  plain `PaperAccount`.
- Fills are at the close, not the next open, because the paper account works on daily closes.
- Without a `universe` the stock list is today's, so delisted companies are missing. No index history
  comes with the repo.
- `check_lookahead` runs without a `universe`.
- NSE charge rates start at April 2023 and BSE's at December 2022.
- How a contract note rounds, and the depository (DP) charge, are not confirmed from an official
  source. `harness_backtest.charges.SOURCES` marks them.

Run the tests with `uv run pytest packages/backtest`.
