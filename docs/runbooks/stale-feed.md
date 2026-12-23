# StaleFeed

## What it means

The exchange is open, and `market` has received no price for more than 30 seconds. Every live price
on the screen may be old. A price that a decision needs is not there.

Prometheus knows the exchange's hours (Monday to Friday, 09:15 to 15:30 IST) and not its holidays. On
a holiday with a live provider this is a false alarm.

## First check

```bash
docker compose exec -T prometheus promtool query instant http://localhost:9090 market_feed_age_seconds
docker compose logs --tail 50 market
```

Look for `market_feed_failed`: the provider refused or dropped the connection. `market` connects again
by itself, at most 30 seconds apart.

## Make it safe

Stop paper trading: press **Stop trading** in the app, or run

```bash
sed -n 's/^HARNESS_API_TOKEN=\(.*\)/header = "Authorization: Bearer \1"/p' .env |
  curl --silent --config - --header 'Content-Type: application/json' \
    --data '{"engaged":true,"reason":"runbook"}' http://localhost:8000/api/v1/paper/kill-switch
```

The answer has `"trading_state":"HALTED"`.

## End it

If the log shows no new try, restart the process:

```bash
docker compose restart market
```

If the provider is down, wait for it. Run the first check again: the age should stay under a few
seconds. Then sign in to the app and press **Allow trading again**.
