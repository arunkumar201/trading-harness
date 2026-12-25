# JobsFailing

## What it means

A background job of the worker ended as failed and is not tried again. The label `kind` says which: for example
`nse_backfill` (daily prices of past days), a forecast or a backtest.

## First check

```bash
docker compose exec -T postgres psql -U harness -d harness -c \
  "SELECT id, attempts, updated_at, left(error, 200) AS error FROM jobs WHERE status = 'failed' ORDER BY updated_at DESC LIMIT 20"
docker compose logs --tail 200 worker | grep job_
```

## Make it safe

Nothing to do: a job places no orders. Forecasts and prices may be a day old, and the app says so.

## End it

Fix what `error` says. Then:

- `nse_backfill` and `bse_backfill`: ask again in the Data panel. For a missing day, see [DailyPricesLate](daily-prices-late.md). The repair job of the next session asks again too.
- A forecast: `docker compose exec worker python -m harness_api.worker.models --help`.
- `paper_day`: a paper account differs from its trades or its prices, or was not checked. See [BooksDiffer](books-differ.md).
  A day that was missed can't be run again. It is missed when no worker ran, or when the day's prices or the account
  had not reached that day by midnight IST.
- A backtest: start it again in the app. One that needs more time or memory: `BACKTEST_RUN_SECONDS`, `BACKTEST_MEMORY_MB`.

The alert ends an hour after the last failure.
