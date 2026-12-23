# ServiceDown

## What it means

Prometheus has had no answer for a minute from the service that the alert names: `api`, `market` or
`worker`, or from an exporter (`postgres`, `redis`). For `core` there is [CoreDown](core-down.md).

- `api`: the app does not work, and no order can be placed.
- `market`: no live prices. The analysis calls its prices stale.
- `worker`: research waits in the queue. Nothing is lost.
- `postgres` or `redis`: only the exporter is gone, so their alerts can't fire until it is back.

## First check

```bash
docker compose ps --all
docker compose logs --tail 50 api market worker postgres-exporter redis-exporter
```

Look for `process_failed`, or for a container that is not `running` and `healthy`.

## Make it safe

Nothing to do: a service that is down places no orders. The others keep working.

## End it

Start what is stopped. This leaves the running ones alone:

```bash
docker compose --profile metrics up --detach --no-recreate
```

If it stops again, the log says why. A setting in `.env` that can't be read stops a process at once.
The alert ends within a minute of the first answer.
