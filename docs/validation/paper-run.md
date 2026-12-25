# The paper run

The exit test of the paper trading phase (issue #110): 20 trading days in a row on real prices, each with a clean check.
The run is the owner's, on the account that their organisation shares. This page says what the app checks, how to read the count, and what to write at the end.

## What happens each evening

From 30 minutes after the close, `worker` checks the paper account of every active organisation. It first waits, until
midnight IST, for two things: the exchange's file of the day, and the account reaching that day. If either doesn't come,
the day has no check.

`core` moves the account to the new day by itself, and Docker Compose runs it. **Without `core`, only using the account
moves it:** opening the paper account in the app, or placing an order (an alert on the day's loss reads it too). So
without `core`, open the paper account each evening, after the day's prices are in and before midnight.

- **Books:** cash, holdings, cost and orders are worked out again from the fills and compared with what is stored.
- **Fills:** each fill since the check before must lie within what its stock traded at that day, in the exchange's daily
  file. It may be 0.1% and ₹0.05 outside, for slippage.

It changes nothing in the account. A difference raises [JobsFailing](../runbooks/jobs-failing.md), and the runbook
[BooksDiffer](../runbooks/books-differ.md) says what to do.

## The count

```bash
docker compose exec worker python -m harness_api.paper_run report
```

Without Docker: `uv run --all-packages python -m harness_api.paper_run report`. Add `--organisation <id>` for another
organisation than the first. It also says how many fills were checked on the clean days: none means that the account
never traded, and the run proves nothing. A day is not clean, and the count starts again, when:

- **no check was made.** A day is checked on its own evening or never, so a worker that was off leaves a gap. Holidays
  from the exchange calendar are no gaps. Special sessions are trading days.
- **a difference is not explained.** When you know why it differed and have fixed it, say so:
  `python -m harness_api.paper_run explain 2026-12-21 "why, and what was fixed"`. Each check says only what it saw, so a
  difference that is still there the next evening counts again.
- **the code of orders, risk or the ledger changed** since the check before. The check hashes the source of each module
  in `harness_api/money_code.py`, and the report names those that changed.

A new price source (`MARKET_PROVIDER`) is a new account, so its count starts from nothing. A run on the sample prices is
a rehearsal, and the report says so.

The record is the audit log: `paper_day.checked` for each check and `paper_day.explained` for each explanation. Rows are
only added, so no day can be rewritten. Back up the database as usual.

## Limits

- The hashes are of the code in `worker`. Deploy `worker`, `api` and `core` from the same build.
- A change and its undoing between two checks is not seen.
- Changes to the database schema, holiday lists, settings or risk limits are not code, and don't start the count again. The audit log
  has each change of limits.
- A fill price inside the day's range but wrong for its moment is not found.

## During the run

1. Deploy one build, turn on real prices, and start with small limits.
2. Each morning, read the report. On a restart, read why, and fix it. Without `core`, open the paper account each
   evening.
3. For each alert in the period, decide whether it was real. If it was not, correct its rule.
4. Note refused orders, restarts and latency from the app and the dashboards.

## Final report

Write it here when the count is 20.

| | |
|---|---|
| Dates of the 20 days | |
| Build (commit) | |
| Price source | |
| Orders, fills, refused orders | |
| Differences, and why each happened | |
| Restarts of the count, and why | |
| Alerts, and which rules were corrected | |
| Restarts of services, latency | |
