# JobsFailing

## What it means

A background job of the worker ended as failed and is not tried again. The label `kind` says which: for example
`nse_daily` (daily prices), `app_prices` (the app's own prices with `MARKET_PROVIDER=bhavcopy`), a forecast or a backtest.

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

- `app_prices`: `docker compose run --rm api oq sync --start 2026-12-21 --end 2026-12-21` with the missing day.
- `nse_daily` and `bse_daily`: see [DailyPricesLate](daily-prices-late.md). The repair job of the next session asks again too.
- A forecast: `docker compose exec worker python -m harness_api.worker.models --help`.
- `account_check`: a paper account differs from its trades, or could not be read. See [BooksDiffer](books-differ.md).
- A backtest: start it again in the app. One that needs more time or memory: `BACKTEST_RUN_SECONDS`, `BACKTEST_MEMORY_MB`.

The alert ends an hour after the last failure.
