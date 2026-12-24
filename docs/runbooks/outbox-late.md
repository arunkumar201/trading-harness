# OutboxLate

## What it means

`core` saves each order event in PostgreSQL and then sends it over Redis. The oldest one has waited for more than 30
seconds. Nothing is lost and the account is right, but screens and alerts that follow the events are late.

## First check

```bash
docker compose logs --tail 200 core | grep outbox_
docker compose ps redis
```

`outbox_paused` with an error of Redis: see [RedisDown](redis-down.md) and [RedisNearlyFull](redis-nearly-full.md).

## Make it safe

Nothing to do.

## End it

When Redis is back, `core` sends what waits by itself, in order. If it doesn't within a minute:
`docker compose restart core`. Do that outside market hours if you can.
