# harness-backtest

Replays a strategy on past NSE and BSE prices through the same paper account that paper trading
uses.

```python
from harness.market import SyntheticProvider
from harness.research import BacktestSpec
from harness_backtest import RankedStrategy, build_report, rerun, run_backtest, run_card

source = SyntheticProvider()
result = run_backtest(source, RankedStrategy(BacktestSpec(lookback=60)))
report = build_report(result)  # JSON-ready, with warnings
card = run_card(result)  # card.to_json() to keep it
assert rerun(card, source).same
```

## Rules

- A strategy is asked after a session closes. The paper account fills an order only at a later
  close, so nothing trades on the price that produced the signal.
- A new decision replaces the run's orders that are still waiting. Sales go first. A buy the account
  can take now goes with them; the others wait until no sale is waiting.
- A strategy returns signals from `on_bar(bars, portfolio)` (`harness.strategy`). It can't ask `bars`
  for a later bar. `harness.construction` sizes the signals inside the gross limit and works out the
  orders: whole shares, sales first, nothing under ₹1,000 unless it sells the last of a stock.
  Pass `sizing=VolatilityTarget()` for equal risk instead of equal weight.
- `TradingRun.step()` is the one code path. A paper trading job calls it once per new session.
- A paper job that restarts saves `account.to_state()` and `run.to_state()` together after each step
  and loads both before the next one (`DatedPaperAccount.from_state`, then `run.restore`). Set the
  price bands again after loading.
- A run's orders are marked with the strategy's id and sent no faster than the account's limit per
  second. In paper trading the account pauses the strategy after its limit of automatic fills, until
  a person calls `resume_strategy`. A backtest doesn't apply that limit and says so in its report.
- `check_lookahead()` scrambles future prices and volumes, then cuts the future off, and fails a
  strategy whose past decisions change, including one that reads the original source. It names the
  first day and the stocks that changed. Data a strategy took before the check started is not
  caught, and neither is a choice made from today's stock list. A strategy that raises once the
  future changed is reported with its error. Weights that differ only in the last digits are not.
- Charges are the NSE rates of the day, and dated price bands hold back fills at a circuit limit
  (`DatedPaperAccount`). Load the exchange's list with `PriceBands.from_csv`; without it every stock
  is assumed to have a 20% band. The report counts the fills held back, by reason, under
  `fills_blocked`.
- `run_backtest(..., universe=IndexUniverse("NIFTY 100", history))` gives the strategy only the
  members of each day, as known at that day's close (`harness_market.IndexHistory` holds them). Days
  with no known list use every stock, and the report says so. It also counts members without prices.
- `run_backtest(..., rules=...)` takes the exchange's rules that paper trading runs with, from
  `harness_api.core.india.indian_rules`. An order then ends with its session, one on a day without a
  session is refused, and tick, lot, band and charges are those of the day. Without them an order
  waits until it fills, which paper trading in the app never does. `tests/parity` plays the same
  sessions both ways and compares every signal, order, refusal, fill and ledger entry.
- Every order passes the paper account's risk checks. A refused or cancelled order is counted in the
  report.
- A risk limit that engages the kill switch stays engaged, and the report says from which day.
- `check_version(source, entry)` runs `check_lookahead()` for a strategy of the registry, on a few
  sessions and stocks and with settings of its own, because a version is code. It keeps the answer
  for the life of the process. `run_spec` and `replay_backtest` put it in their report. The app's
  chat processes stay, so only the first replay of each strategy pays for it (about a second); a
  background run has a process of its own and checks again.

## What a run hands back

`run_backtest` returns a `RunResult`: the equity and the decisions of each session, every order as it
ended (refused ones with their reason), the fills, every ledger entry, `refusals` by reason code, and
the `versions` of the data, code, limits and charges. Each version is a hash of the content, so an
uncommitted change or a corrected price shows too. The same run gives the same bytes from
`result.to_json()`.

## In the app

`run_spec(source, BacktestSpec(...), on_session=...)` is what the app's worker runs. It returns a
`harness.research.BacktestReport`, the shape of the quick backtest, with `engine="paper"`, this
package's own figures in `figures` and the run card. `plan_run` checks a spec first and gives the
fingerprint by which the app knows that it has done a run before. The strategy comes from `STRATEGIES`
by name and version. The days that only feed the first ranking are left out of the result.

`costs` names the broker, as in the quick version: `full_service` adds 0.5% brokerage and `zero` turns
all charges off.

## The report

Every figure is about the past, after costs, and against a benchmark.

- `metrics` holds return, volatility, Sharpe ratio, the largest fall and its length in sessions,
  yearly turnover, costs and their share of the profit, win rate, trades, and `exposure`, the average
  share of the money that was in stocks. A figure that can't be worked out is `None`, and
  `not_defined` says why.
- `before_costs` is the same trades with charges and slippage given back.
- `benchmark` holds equal parts of every stock the strategy could choose, after the same charges and
  slippage. It is evened out on the run's own decision days, at most every 21 sessions.
- `periods` shows each calendar year by itself. `sharpe_interval` is a 95% range from resampled days.
- `warnings` name the weak points. Among them: few trades, less than a year, made-up prices, half of
  the profit from one stock or one month, no index history, and charges not confirmed.
- `build_report(result, lookahead=check_lookahead(...))` puts the look-ahead check in the report.
  Without it the report warns that nobody checked.
- When a risk limit stopped the run, all of these end on that day (`from`, `to` and `sessions` say
  so), and `whole_period` has the same figures for every session, with what was still held. `periods`
  (the calendar years) and `equity` always cover every session.

`walk_forward(source, {"fast": make_fast, "slow": make_slow})` picks the choice with the best Sharpe
ratio on 252 sessions, runs it on the next 63, and goes on from there. Its figures cover the test
periods only.

A run card holds the settings, the versions, the git commit, the seed of the resampling, when the run
started and ended, and a hash of the outcome. `rerun(card, source)` does the run again and says
whether the hash is the same and which versions changed. The card holds no prices: `source` must
still have them (`StoredHistory(..., version=...)` pins a stored version). Pass a strategy or sizing
rule of your own, and a `universe`, to `rerun` again. A run with its own `account_factory` can't be
done again from a card.

## Why the quick version gives another number

`harness.research.run_backtest`, behind the chat's `run_backtest`, works a backtest out with arrays. It is for
trying ideas. On the same strategy it differs from this package in these ways:

| | Quick (`harness.research`) | This package |
|---|---|---|
| Shares | parts of a share | whole shares; what is left stays in cash |
| Cash | all of it invested | 2% kept back for slippage and charges |
| Sales and buys | at the same moment | a buy that needs a sale's cash waits for it |
| Risk limits, price bands | none | the paper account's; an order can be refused or wait |
| Charges | one broker's rates for every year | the rates of the day, and the depository charge |
| Small changes | traded | left out under ₹1,000, unless they sell the last of a stock |

With no charges, one purchase and wide limits, the two agree to within one share of each stock after
the 2% is taken into account. A test checks that.

## Month-end and other calendar rules

A strategy sees prices up to `bars.session` and gets no trading calendar. Don't work out the
last session of a month from the dates of a price table taken when the strategy was built:
`check_lookahead()` fails it, although holidays are known in advance, because it can't tell those
dates from other news in later prices. Ask the exchange calendar instead:

```python
from calendar import monthrange
from datetime import timedelta

from harness.calendar import SessionCalendar

calendar = SessionCalendar()  # sample_calendar() for SyntheticProvider


def is_month_end(day):  # day = bars.session
    last = day.replace(day=monthrange(day.year, day.month)[1])
    return calendar.session_count(day + timedelta(days=1), last) == 0
```

`SessionCalendar` raises `CalendarGap` for a year with no NSE holiday list. Pass such a year's list as
`extra_holidays`. To trade on the first session of a month you need no calendar: compare the months of
the last two dates in `bars.panel(...)`.

## Not done yet

- `check_lookahead` runs without `rules`.
- Fills are at the close, not the next open, because the paper account works on daily closes.
- Without a `universe` the stock list is today's, so delisted companies are missing. No index history
  comes with the repo.
- `check_lookahead` runs without a `universe`.
- NSE charge rates start at April 2023, so a run with charges starts there at the earliest and its
  report says so. Earlier prices still feed the first ranking. BSE's start at December 2022.
- Charges are NSE's for every share. A US share can't be ordered, so it can't be tested here.
- How a contract note rounds, and the depository (DP) charge, are not confirmed from an official
  source. `harness.charges.SOURCES` marks them.

Run the tests with `uv run pytest packages/backtest`.
