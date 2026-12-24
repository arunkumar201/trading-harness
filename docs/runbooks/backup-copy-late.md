# BackupCopyLate

## What it means

The copy at `BACKUP_COPY_TO` is over 6 hours old. The backups on this server go on. If the server is lost now, those
hours are lost with it.

## First check

```bash
docker compose logs --tail 50 backup
```

`backup_copy_failed` stands after the error of rclone. Check `BACKUP_COPY_TO` and `rclone.conf`: a login may have ended,
or the other place may be full.

## Make it safe

Nothing to do for trading. If the other place stays away for longer, copy `BACKUP_DIR` to another computer by hand. The
files are encrypted. Never copy the key to the same place.

## End it

Run `scripts/backup.sh`. It takes a backup and a copy, and prints what goes wrong. The alert ends within a few minutes.
