# RedisDown

## What it means

The exporter has not reached the store (Valkey, in the container `redis`) for a minute. Live prices stop, and events and queued research
wait. The paper account is in PostgreSQL and is safe.

## First check

```bash
docker compose ps --all redis
docker compose logs --tail 50 redis
docker compose exec -T redis valkey-cli ping
```

If it answers `PONG`, the exporter can't sign in: look at `docker compose logs redis-exporter`.

## Make it safe

Nothing to do: events wait in PostgreSQL and go out when it is back. The analysis calls its prices
stale. Don't delete the `valkey-data` volume: it holds messages that nobody has read yet.

## End it

```bash
docker compose up --detach --wait redis
curl --silent http://localhost:8000/readyz
```

`readyz` shows `"redis":"ok"`. The other processes connect again by themselves.

## Move from Redis to Valkey

An installation from before Valkey has its saved file in the volume `redis-data`. Valkey can't read
what Redis 8 wrote ("Can't handle RDB format version 12"), so it starts empty in a new volume,
`valkey-data`. The old volume stays as it was. Starting empty is safe:

- Orders, the ledger, research and jobs are in PostgreSQL. So is every event, in `domain_events`, and one that
  was not sent yet waits in `outbox`.
- The rest is cached answers, prices that are sent again, and counts of requests that last a minute.
- No process of this app reads the topics yet. If you added a consumer, it must finish first.

1. While the old version still runs, look for work that is left:

   ```bash
   for topic in orders market alerts jobs; do
     docker compose exec -T redis redis-cli xinfo groups "harness:bus:$topic"
     docker compose exec -T redis redis-cli xlen "harness:bus:$topic.dead"
   done
   ```

   `ERR no such key`, an empty list and `0` mean that nothing is left. Otherwise wait until each group shows
   `pending` 0 and `lag` 0, and send dead letters again as [DeadLetters](dead-letters.md) says.
2. Outside market hours, check out the new version and run `scripts/start.sh`, or
   [release](release.md) it. `REDIS_URL` and `REDIS_PASSWORD` stay as they are.
3. `docker compose exec -T redis valkey-cli info server | grep valkey_version` shows the version.

**Go back:** check out the old version and start or release that. It finds `redis-data` as it left it. Events sent since
the move are in PostgreSQL only. An app from before the integrations (pull request #227) needs
Redis 8.2 for its events. So never run its images with the new `compose.yaml`: the events would wait in `outbox`.

**Clean up,** when you will not go back. This deletes the old file for good:
`docker volume rm trading-harness_redis-data`
