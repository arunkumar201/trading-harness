# Runbooks

One page for each alert in [`infra/observability/alerts.yml`](../../infra/observability/alerts.yml):
what it means, what to look at first, how to make it safe, and how to end it.

Alerts need `scripts/start.sh --metrics` and show at http://localhost:9090/alerts. Run the commands
from your clone. To see what fires now:

```bash
docker compose exec -T prometheus promtool query instant http://localhost:9090 'ALERTS{alertstate="firing"}'
```

| Alert | When |
|---|---|
| [ServiceDown](service-down.md) | A service has not answered for a minute |
| [CoreDown](core-down.md) | The one writer of the paper account is not answering |
| [StaleFeed](stale-feed.md) | No price for 30 seconds while the exchange is open |
| [DeadLetters](dead-letters.md) | A message was given up on |
| [ApiErrors](api-errors.md) | More than 5% of requests fail |
| [ApiSlow](api-slow.md) | 1 in 100 requests takes over a second |
| [DailyPricesLate](daily-prices-late.md) | A session's daily prices were not there by 08:00 IST |
| [PostgresDown](postgres-down.md) | No database |
| [RedisDown](redis-down.md) | No Redis |
| [RedisNearlyFull](redis-nearly-full.md) | Redis is over 85% full |

## Not watched yet

These have no metric, so there is no alert. Until then, look yourself:

| What | Where to look |
|---|---|
| The books don't add up | `reconciliation_differences` in `docker compose logs api` |
| Events wait more than 30 seconds to go out | `outbox_late` and `outbox_paused` in `docker compose logs api` |
| 80% of the daily loss limit is used | Nowhere yet. The app acts only at the full limit |
| The last backup is older than 26 hours | The date of the newest backup file |
