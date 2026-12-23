# PostgresDown

## What it means

The exporter has not reached PostgreSQL for a minute. The app can't read or save anything: no order is
placed, and the bus waits. No finished order is lost, because an order counts only once it is saved.

## First check

```bash
docker compose ps --all postgres
docker compose logs --tail 50 postgres
docker compose exec -T postgres pg_isready -U harness
df -h .
```

If `pg_isready` says `accepting connections`, the exporter can't sign in: look at
`docker compose logs postgres-exporter`.

## Make it safe

Nothing to do: without its database the app refuses orders. Don't delete the `postgres-data` volume,
and never run `scripts/stop.sh --delete-data` here: both erase everything.

## End it

If the disk is full, free some space first. Then:

```bash
docker compose up --detach --wait postgres
curl --silent http://localhost:8000/readyz
```

The API connects again by itself, and `readyz` shows `"database":"ok"`. If PostgreSQL says that its
files are damaged, keep the volume and restore a backup into a new one.
