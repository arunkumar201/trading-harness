# Lead rules: the runs of the gate

The gate was fixed in code before any run on real prices
(`packages/analysis/src/harness_analysis/leads/gate.py`). The rules are tuned on days before 2025-01-01, and the gate
judges only the days from 2025-01-01 on. It passes when, after 5 and after 20 sessions alike:

1. 100 or more leads have finished,
2. the leads gained more than the average scanned stock, and
3. the lower end of a 90% range of that gain is above 0. The range comes from drawing whole blocks of 20 sessions, with a
   fixed seed, so the same data gives the same answer.

```bash
uv run --all-packages python -m harness_analysis.leads --data bhavcopy --gate                  # every rule
uv run --all-packages python -m harness_analysis.leads --data bhavcopy --gate --rule breakout  # one rule
```

| Exit code | Meaning | A row is written |
|---|---|---|
| 0 | `pass` | yes |
| 1 | `fail` | yes |
| 2 | `not enough data`: too few finished leads, or under 40 sessions | yes |
| 3 | No answer: sample prices, no names file, wrong options, or the run broke | no |

The command adds each run to the table below. Commit the row with the code that it ran on. A failed run is never removed.

What the figures leave open:

- Renamed stocks still count as two: the old prices stay under the old symbol.
- A fund that the names file does not list counts as a stock.

No prices are written here. The data version is a hash of every price and announcement that went in, and the code version
one of the code that decides the result.

## Runs

| Run on | Rule | Slippage a side | News from | Data version | Code version | Result |
|---|---|---|---|---|---|---|
