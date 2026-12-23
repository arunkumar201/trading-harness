# ApiErrors

## What it means

For five minutes, more than 1 in 20 requests to the API has failed with a 5xx answer.

## First check

Which routes, and why:

```bash
docker compose exec -T prometheus promtool query instant http://localhost:9090 \
  'sum by (route, status) (rate(http_requests_total{job="api",status=~"5.."}[5m])) > 0'
docker compose logs --since 15m api | grep -E 'request_failed|database_unavailable' | tail -5
```

`database_unavailable` means that PostgreSQL is the cause: go to [PostgresDown](postgres-down.md).

## Make it safe

If a route under `/api/v1/paper` fails, an order may show an error although it was placed.

Stop paper trading: press **Stop trading** in the app, or run

```bash
sed -n 's/^HARNESS_API_TOKEN=\(.*\)/header = "Authorization: Bearer \1"/p' .env |
  curl --silent --config - --header 'Content-Type: application/json' \
    --data '{"engaged":true,"reason":"runbook"}' http://localhost:8000/api/v1/paper/kill-switch
```

The answer has `"trading_state":"HALTED"`.

## End it

Fix what the log names. If it started with an update, go back to the version before it. If the API
hangs, restart it:

```bash
docker compose restart api
```

The alert looks at the last five minutes, so it ends about five minutes after the last error. Then
sign in to the app and press **Allow trading again**, if you stopped it.
