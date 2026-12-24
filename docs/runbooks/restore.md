# Backup and restore

Targets: lose at most 5 minutes of data, and be back within 1 hour. The first follows from the
settings: PostgreSQL hands over its changes every minute. The second is not measured yet (#104).

## What is kept

| What | How often | Where, under `BACKUP_DIR` |
|---|---|---|
| Base backup of the whole database | daily at `BACKUP_AT` (02:00 IST), and when `scripts/backup.sh` runs | `<cluster>/base/<UTC time>/base.tar.gz.age` |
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
4. Set a second place, below. One disk or one server can be lost.

From then on the `backup` container takes one each day. One that was missed, because the computer was off, is taken
at the next start. If you had `scripts/backup.sh` in cron, take it out. `docker compose logs backup` shows what it did.

After each good backup it removes those older than `BACKUP_KEEP_DAYS` (30), and the changes that only they needed. The
newest two always stay, and so does everything of another database. A full disk stops the archive, and PostgreSQL then
keeps the changes until its own disk is full too.

## A copy in another place

Backups are encrypted before they leave, and the key never does. [rclone](https://rclone.org) copies them every 15
minutes, to S3, SFTP, another NAS and many more.

1. Run `rclone config` on any computer and make a remote, such as `offsite`. It writes an `rclone.conf`.
2. Put that file on the server outside the clone, readable by its owner only (`chmod 600`).
3. In `.env`: `BACKUP_COPY_CONFIG=/full/path/rclone.conf` and `BACKUP_COPY_TO=offsite:my-backups`.
4. `scripts/start.sh`, then `scripts/backup.sh`. It stops with an error when the copy fails.

A copied file is never written again, so damage here can't reach the copy. Nothing is deleted there unless you set
`BACKUP_COPY_KEEP_DAYS`. For more safety give that login no right to delete, and set the limit in the storage itself.

## Restore

```bash
scripts/restore.sh --into harness_restore_test                                   # everything
scripts/restore.sh --into harness_restore_test --time "2026-12-22 14:30+05:30"   # as at 14:30:00
```

It restores into a new volume of that name, and the files into `<name>-files`. It never writes to a
database that exists. It then prints the checks: the audit chain, each ledger and its cash, and the
rows in every table. Compare these with what you expect. Your app keeps running on its old data.

Add `--switch` to run the app on the result right after the checks pass. It stops the app, sets the two volumes in `.env`,
starts the app or the release that ran, checks it and takes a new backup. It prints the two old lines, to go back.

## The server is gone

1. On a new computer with Docker, clone the repo and put back four things that you kept somewhere else: `.env`, the backup
   key at `~/.config/trading-harness/backup.key`, `rclone.conf`, and `release.env` if you use releases.
2. In `.env`, empty `POSTGRES_VOLUME` and `MARKET_VOLUME`.
3. `scripts/restore.sh --into harness_new --from-copy --switch`
4. With releases, then `infra/deploy/deploy.sh release.env`. Point the domain at the new address.
5. Check the account in the app, then allow trading.

## Switch the app to the restored copy by hand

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
