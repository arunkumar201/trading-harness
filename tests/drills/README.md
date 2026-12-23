# Failure drills

One command breaks one part of a throwaway copy of the app, checks what the app does, mends it and checks again.
The copy is removed afterwards, and an app that is already running is not touched. No keys are needed.

```bash
uv run --all-packages python tests/drills/run.py --case redis-lost           # in Docker
uv run --all-packages python tests/drills/run.py --case redis-lost --local   # without Docker
uv run --all-packages python tests/drills/run.py                             # every case, about an hour
uv run --all-packages python tests/drills/run.py --case two-core --plant no-lease   # must fail
uv run --all-packages pytest tests/drills                                    # the runner's own tests
```

| Case | What breaks | What must happen | Alert |
|---|---|---|---|
| `core-killed` | `core` dies while orders come in | Orders refused, prices move, no saved order lost or doubled | `ApiErrors`, only while orders keep failing |
| `core-paused` | `core` hangs for longer than its lease | The API says that it can't tell, and the same order sent again is placed once | none exists: Prometheus doesn't watch `core` |
| `two-core` | A second `core` starts, then the first one hangs | Only the owner of the lease writes, and the other one takes over | none is due |
| `redis-lost`, `redis-paused` | Redis is gone, or hangs | Orders saved, prices marked stale, events sent later | `RedisDown`, or `ServiceDown` when the exporter hangs too |
| `redis-slow` | Redis is frozen for 0.7 of every second | Orders saved, prices move | none exists |
| `postgres-lost`, `postgres-paused` | PostgreSQL is gone, or hangs | Orders refused, trading HALTED, prices move | `PostgresDown`, or `ServiceDown` when the exporter hangs too |
| `postgres-slow` | PostgreSQL is frozen for 0.7 of every second | Every order saved, prices move, trading stays on | `ApiSlow` needs 10 minutes, so it isn't waited for |
| `feed-stopped` | The price provider goes quiet | Prices marked stale, no fill on an old price | The app's own stale feed alert, in the inbox |
| `market-paused` | `market` hangs | The same | The same, and `ServiceDown` |
| `ai-slow` | The AI model is slow and uses too many tokens | Chat gives up in time, research stops at its budget | none exists |
| `worldmonitor-down` | WorldMonitor is gone | Its health says so, orders and prices go on | none exists |
| `worker-killed` | `worker` dies in the middle of a job | The job is taken up again and finished once | none exists: a dead worker drops out of Prometheus |
| `disk-full` | PostgreSQL has no room left | Writes refused, nothing saved is lost | `ApiErrors`, only while orders keep failing |

`--local` runs the same checks on real processes, with the PostgreSQL and Redis installed on this computer in place of the
versions in `compose.yaml`. It can't check the alerts of Prometheus and says so in the table. `disk-full` then needs root on
Linux.
