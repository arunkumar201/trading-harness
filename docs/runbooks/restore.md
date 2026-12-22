# Backup and restore

Targets: lose at most 5 minutes of data, and be back within 1 hour. The first follows from the
settings: PostgreSQL hands over its changes every minute. The second is not measured yet (#104).

## What is kept

| What | How often | Where, under `BACKUP_DIR` |
|---|---|---|
| Base backup of the whole database | when `scripts/backup.sh` runs | `<cluster>/base/<UTC time>/base.tar.gz.age` |
| The app's files (the `market-data` volume) | with each base backup | `.../files.tar.gz.age` |
| Database changes (WAL) | every minute | `<cluster>/wal/` |

Files have no minute-by-minute archive: they come back as they were at the base backup. Redis is not
backed up.

## Set up, once

1. Set `BACKUP_DIR` in `.env`, best on another disk. The default is `./backups`. On a Mac, Docker must
   share that folder (Docker Desktop, Settings, Resources, File sharing).
2. Run `scripts/start.sh`, then `scripts/backup.sh`. The first run makes the key at
   `~/.config/trading-harness/backup.key`, or at `BACKUP_KEY_FILE`.
3. **Copy the key off this computer**, such as into a password manager. Without it no backup can be
   read. Never store it beside the backups.
4. Run a backup every day. With cron (`crontab -e`), from your clone:

   ```
   0 2 * * * cd /path/to/trading-harness && scripts/backup.sh >>backup.log 2>&1
   ```

Nothing is deleted by itself. To free space, remove old folders under `<cluster>/base/`, and the
files in `<cluster>/wal/` older than the oldest base backup that you keep. A full disk stops the
archive, and PostgreSQL then keeps the changes until its own disk is full too.

## Restore

```bash
scripts/restore.sh --into harness_restore_test                                   # everything
scripts/restore.sh --into harness_restore_test --time "2026-12-22 14:30+05:30"   # as at 14:30:00
```

It restores into a new volume of that name, and the files into `<name>-files`. It never writes to a
database that exists. It then prints the checks: the audit chain, each ledger and its cash, and the
rows in every table. Compare these with what you expect. Your app keeps running on its old data.

## Switch the app to the restored copy

1. `scripts/stop.sh`
2. In `.env`, set `POSTGRES_VOLUME=<name>` and `MARKET_VOLUME=<name>-files`.
3. On a new computer also copy the old `.env`: the restored database keeps its old passwords.
4. `scripts/start.sh`, then `scripts/check.sh`.
5. `scripts/backup.sh`, to start fresh from the restored state.

Compose warns that it did not create these volumes. That is expected. Keep the old volumes until you
are sure.

## When it refuses

- **`DAMAGED: <file>`**: that file changed or is cut short, or the key is wrong. Nothing was restored.
  Use a copy of the file. Without one, move it out of the folder and restore to a minute before it.
  A damaged base backup: move its folder away, and the one before it is used.
- **`MISSING: a WAL file`**: the archive has a hole. Put the file back. Without it, move the files
  after the hole out of the folder.
- **Target was not reached**: the archive holds nothing newer than `--time`. Leave `--time` out.

## The weekly check

`infra/backup/test.sh` backs up sample data, restores it to a chosen minute and damages files, in
containers of its own. CI runs it every Monday. Run it yourself after a change to these tools.
