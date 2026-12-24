# RedisNearlyFull

## What it means

The store (Valkey, in the container `redis`) uses more than 85% of the memory it may use. At 100% it refuses every write, so that it never
drops a queued job: events, research and live prices then stop.

## First check

How full it is, and the biggest keys:

```bash
docker compose exec -T redis valkey-cli info memory | grep -E "used_memory_human|maxmemory_human"
docker compose exec -T redis valkey-cli --memkeys
```

## Make it safe

Give it more room until its next restart, if the computer has it:

```bash
docker compose exec -T redis valkey-cli config set maxmemory 1gb
```

## End it

A stream that grows is one that nobody reads. For `harness:bus:orders`, see who is behind:

```bash
docker compose exec -T redis valkey-cli xinfo groups harness:bus:orders
```

Start the process whose `lag` grows. Finished messages are then dropped by themselves. If it just
needs more, raise `--maxmemory` in `compose.yaml`. Never run `flushall` or delete a `harness:bus:` key:
that loses messages.
