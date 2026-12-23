# RedisDown

## What it means

The exporter has not reached Redis for a minute. Live prices stop, and events and queued research
wait. The paper account is in PostgreSQL and is safe.

## First check

```bash
docker compose ps --all redis
docker compose logs --tail 50 redis
docker compose exec -T redis redis-cli ping
```

If it answers `PONG`, the exporter can't sign in: look at `docker compose logs redis-exporter`.

## Make it safe

Nothing to do: events wait in PostgreSQL and go out when Redis is back. The analysis calls its prices
stale. Don't delete the `redis-data` volume: it holds messages that nobody has read yet.

## End it

```bash
docker compose up --detach --wait redis
curl --silent http://localhost:8000/readyz
```

`readyz` shows `"redis":"ok"`. The other processes connect again by themselves.
