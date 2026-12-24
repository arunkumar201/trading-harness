# Operations

What it takes to run the app on a server, on one page. Each alert has [a page of its own](README.md).

## Before the first user

1. A Linux server with Docker, a domain that points at it, and ports 80 and 443 open. Nothing else needs to be open.
2. `scripts/setup.sh --env-only`. Then in `.env`:

   ```
   HTTPS_DOMAIN=trade.example.com
   HTTPS_BIND_ADDRESS=0.0.0.0
   COMPOSE_PROFILES=https,metrics
   BACKUP_DIR=/another/disk/backups
   TWO_STEP_REQUIRED=admins
   ```

3. One channel for alerts: `HARNESS_NOTIFY_EMAIL_*`, `HARNESS_NOTIFY_WEBHOOK_*` or `HARNESS_NOTIFY_TELEGRAM_*`.
4. A second place for backups: [Backup and restore](restore.md).
5. `scripts/start.sh`, or a release with `infra/deploy/deploy.sh` ([Release](release.md)). Then `scripts/check.sh`.
6. `scripts/backup.sh`. Keep `.env`, the backup key and `rclone.conf` in a password manager. Without them no backup can be used.
7. Send a test alert, and see it arrive:

   ```bash
   docker compose exec alertmanager amtool --alertmanager.url=http://localhost:9093 \
     alert add alertname=Test severity=warning --annotation=summary="Test alert"
   docker compose logs --tail 5 notifier
   ```

8. Let a service outside this server open `https://trade.example.com/healthz` every few minutes. If the server is gone, no
   alert can leave it.

## What runs by itself

| When (IST) | What | If it fails |
|---|---|---|
| From 18:00 on session days | Daily prices, and the app's own with `MARKET_PROVIDER=bhavcopy` | [DailyPricesLate](daily-prices-late.md), [JobsFailing](jobs-failing.md) |
| From 18:30 on session days | Forecasts | [JobsFailing](jobs-failing.md) |
| 21:00 on session days | Fills older gaps in the daily prices | [JobsFailing](jobs-failing.md) |
| 02:00 each day | Base backup, then old ones are removed | [BackupLate](backup-late.md) |
| Every minute | Changes of the database to the archive | [BackupArchiveFailing](backup-archive-failing.md) |
| Every 15 minutes | Copy of the backups, with `BACKUP_COPY_TO` | [BackupCopyLate](backup-copy-late.md) |
| Before it ends | A new certificate | `docker compose logs https` |

## Once a month

- Restore the newest backup beside the running app: `scripts/restore.sh --into check_$(date +%Y%m)`. Note how long it took, then
  remove the two volumes that it names.
- `df -h`, and `docker compose exec api python -m harness_api.audit verify`.

## Once a year

The exchange's holiday list needs the new year before 1 January.

## Something is wrong

| What | First |
|---|---|
| An order that nobody wants, or prices that can't be right | `scripts/halt.sh "reason"`: [stop trading](kill-switch.md) |
| Nobody can open the app | `scripts/check.sh`, then `docker compose ps --all` |
| The last release broke it | `infra/deploy/rollback.sh`: [Release](release.md) |
| Data is wrong or gone | [Restore](restore.md) to the minute before, into a new copy |
| Someone got in | `scripts/halt.sh "reason"`, `docker compose stop https web`, then change `HARNESS_PASSWORD`, `HARNESS_API_TOKEN` and `CORE_SECRET` in `.env`, and start again |
| The server is gone | [Restore on a new one](restore.md#the-server-is-gone) |
| Too many requests from one address | It gets status 429 by itself. Lower `WEB_REQUESTS_PER_SECOND`, or block the address in the server's firewall |
