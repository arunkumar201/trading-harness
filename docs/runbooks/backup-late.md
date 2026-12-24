# BackupLate, BackupArchiveFailing and BackupCopyLate

## What it means

- `BackupLate`: the newest base backup is older than 26 hours, or there is none. The changes since then are still
  archived every minute, so little is lost yet.
- `BackupArchiveFailing`: PostgreSQL can't write its changes to `BACKUP_DIR`. It keeps them, and its own disk fills up.
- `BackupCopyLate`: the copy at `BACKUP_COPY_TO` is over 6 hours old. If this server is lost now, so are those hours.

## First check

```bash
docker compose logs --tail 50 backup postgres
df -h
```

| The log says | Do |
|---|---|
| `backups_need_a_key` | Run `scripts/backup.sh` once, and copy the key off this computer |
| `No space left on device` | Free space, or point `BACKUP_DIR` at a bigger disk and lower `BACKUP_KEEP_DAYS` |
| `PostgreSQL does not answer on its socket` | See [PostgresDown](postgres-down.md) |
| An error of rclone | Check `BACKUP_COPY_TO` and `rclone.conf`: a login may have ended |

`BACKUP_AT=off` in `.env` also ends in `BackupLate`.

## Make it safe

Nothing to do for trading. Don't delete files in `<cluster>/wal/` by hand: a hole there ends every restore at that point.

## End it

Run `scripts/backup.sh`. It takes a backup and a copy, and prints what goes wrong. The alerts end within a few minutes.
