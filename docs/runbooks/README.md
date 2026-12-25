# Runbooks

One page for each alert in [`infra/observability/alerts.yml`](../../infra/observability/alerts.yml):
what it means, what to look at first, how to make it safe, and how to end it.

Alerts need `scripts/start.sh --metrics`. They show at http://localhost:9090/alerts, are logged by the
`notifier` container, and go to the channels of `HARNESS_NOTIFY_*` in `.env`. The daily and the emergency work is in
[operations](operations.md), and switching from sample to real data is in [real data](real-data.md). Run the commands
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
| [JobsFailing](jobs-failing.md) | A background job failed for good |
| [BackupLate](backup-late.md) | The newest backup is older than 26 hours, or there is none |
| [BackupArchiveFailing](backup-archive-failing.md) | PostgreSQL can't archive its changes |
| [BackupCopyLate](backup-copy-late.md) | No copy to the other place for 6 hours |
| [BooksDiffer](books-differ.md) | The paper account doesn't match its trades |
| [AccountsNotReady](accounts-not-ready.md) | Accounts of later organisations take no orders |
| [OutboxLate](outbox-late.md) | Order events wait over 30 seconds |

## Not watched yet

These have no metric, so there is no alert. Until then, look yourself:

| What | Where to look |
|---|---|
| 80% of the daily loss limit is used | Nowhere yet. The app acts only at the full limit |
| The disk is nearly full | `df -h`, and `docker system df` |
| The whole server is down | Only something outside it can tell. See [operations](operations.md) |
