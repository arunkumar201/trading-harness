# BackupArchiveFailing

## What it means

PostgreSQL can't write its newest changes to `BACKUP_DIR`. It keeps them, so its own disk fills up. A restore would end
at the last change that was archived.

## First check

```bash
docker compose logs --tail 50 postgres backup
df -h
```

| The log says | Do |
|---|---|
| `No space left on device` | Free space, or point `BACKUP_DIR` at a bigger disk and lower `BACKUP_KEEP_DAYS` |
| `Permission denied` | The folder `BACKUP_DIR` must be one that the `postgres` container can write to |

## Make it safe

Watch the disk of PostgreSQL: when it is full, the database stops and with it all orders. Don't delete files in
`<cluster>/wal/` or in PostgreSQL's own `pg_wal` by hand.

## End it

Put right what the log names. PostgreSQL tries again by itself and catches up. Then run `scripts/backup.sh`: it ends
well only when archiving works. The alert ends within a few minutes.
