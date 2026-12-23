# ApiSlow

## What it means

For ten minutes, 1 in 100 API requests has taken more than a second. Chat and streams don't count.

## First check

Which routes, slowest first, in seconds, and how busy the containers are:

```bash
docker compose exec -T prometheus promtool query instant http://localhost:9090 \
  'topk(5, histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket{job="api"}[5m]))))'
docker stats --no-stream
```

A route without requests in the last five minutes shows `NaN`.

## Make it safe

Nothing is unsafe: prices and orders are right, only late. Stop big backtests while you look.

## End it

- The database is slow: look for queries that run for long.

  ```bash
  docker compose exec -T postgres psql -U harness -d harness -c \
    "select pid, now() - query_start as runs, left(query, 80) as query from pg_stat_activity where state = 'active' order by runs desc limit 5"
  ```

- The API uses a whole processor: a backtest or the live analysis is the likely cause.
- One route only: it is the code. Open an issue with the route and the time.
