# BackupArchiveFailing

## What it means

PostgreSQL can't write its changes to `BACKUP_DIR`. It keeps them, so its own disk fills up, and a restore can only go
back to the last change that was archived.

## First check

```bash
docker compose logs --tail 50 backup postgres
df -h
```

`No space left on device`: free space, or point `BACKUP_DIR` at a bigger disk and lower `BACKUP_KEEP_DAYS`.

## Make it safe

Nothing to do for trading. Don't delete files in `<cluster>/wal/` by hand: a hole there ends every restore at that point.

## End it

Once PostgreSQL can write there again, it archives what it kept by itself. Then run `scripts/backup.sh`, which prints
what goes wrong. The alert ends within a few minutes.
