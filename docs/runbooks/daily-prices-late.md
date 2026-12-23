# DailyPricesLate

## What it means

The worker looked for the last session's daily prices from 18:00 IST, every 15 minutes, and they were
still not there at 08:00 IST the next day. The alert names the source: `nse`, `bse` or `sample`. It shows
for an hour, once for each session.

Nothing on the screen changes: the app does not show these prices yet.

## First check

```bash
docker compose exec -T postgres psql -U harness -d harness -c \
  "select source, day, status, rows, error from daily_price_days order by day desc, source limit 10"
docker compose logs --since 24h worker | grep daily_price | tail -10
```

`missing` means that the exchange had no file. `failed` means that the file could not be read, and `error`
says why.

## Make it safe

Nothing to do: no order uses these prices. Don't write a day by hand, or it counts as complete.

## End it

The worker looks again until 18:00 IST, and its repair job fills older gaps each session evening. To fetch
the days yourself:

```bash
docker compose exec -T worker python -m harness_api.worker.backfill nse 2026-12-21 2026-12-22
```

If the exchange moved its file or changed its layout, no retry helps: the reader needs a fix. Open an issue
with the `error`.
