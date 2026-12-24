# BackupLate

## What it means

The newest base backup is older than 26 hours, or there is none. The changes since then are still archived every
minute, so little is lost yet.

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

`BACKUP_AT=off` in `.env` also ends in this alert.

## Make it safe

Nothing to do for trading. Don't delete files in `<cluster>/wal/` by hand: a hole there ends every restore at that point.

## End it

Run `scripts/backup.sh`. It takes a backup and prints what goes wrong. The alert ends within a few minutes.
