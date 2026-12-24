# BackupCopyLate

## What it means

The copy at `BACKUP_COPY_TO` is over 6 hours old. If this server is lost now, so are those hours.

## First check

```bash
docker compose logs --tail 50 backup postgres
df -h
```

An error of rclone: check `BACKUP_COPY_TO` and `rclone.conf`. A login may have ended.

## Make it safe

Nothing to do for trading. Don't delete files in `<cluster>/wal/` by hand: a hole there ends every restore at that point.

## End it

Run `scripts/backup.sh`. It takes a backup and a copy, and prints what goes wrong. The alert ends within a few minutes.
