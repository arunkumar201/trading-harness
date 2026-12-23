# Running the app

You need Docker. To edit code you also need [uv](https://docs.astral.sh/uv/), Node.js 24 and [pnpm](https://pnpm.io/).

| Command | What it does |
|---|---|
| `scripts/setup.sh` | Makes `.env` with local passwords and installs the packages |
| `scripts/start.sh` | Builds and starts everything in Docker. Add `--metrics` or `--worldmonitor` |
| `scripts/seed.sh` | Loads sample data into the running app |
| `scripts/check.sh` | Checks that the running app works |
| `scripts/stop.sh` | Stops everything and keeps your data |
| `scripts/dev.sh` | Runs the four processes and the web app without Docker, with live reload. Add `--postgres` for a PostgreSQL in Docker instead of a SQLite file |
| `scripts/test.sh` | Runs the tests |
| `scripts/lint.sh` | Checks style and types. Add `--fix` to correct what it can |

No keys are needed to start. `.env.example` lists each one and what it adds.

| Address | What |
|---|---|
| http://localhost:3100 | The app |
| http://localhost:8000/docs | API reference |
| http://localhost:3001 | Grafana, with `--metrics` (user `admin`, password in `.env`) |
| http://localhost:9090 | Prometheus, with `--metrics` |
| http://localhost:3000 | WorldMonitor, with `--worldmonitor` |

## Good to know

- **Only this computer can open the app.** Sign in with `HARNESS_PASSWORD` from `.env`; scripts send `HARNESS_API_TOKEN`. `scripts/setup.sh` makes both. To let others in, set `BIND_ADDRESS` in `.env`. The web container refuses to start without both. Put a proxy with HTTPS in front before you open it to the internet.
- **Real NSE prices:** set `MARKET_PROVIDER=bhavcopy` in `.env`, load the files with `docker compose run --rm api oq sync --start 2024-01-01 --end 2024-12-31`, then run `scripts/start.sh`. They stay in the `market-data` volume.
- **Database roles:** the app signs in as `harness_app` and the metrics exporter as `harness_monitor`. `harness` is the superuser, for backups and repairs. `scripts/start.sh` adds the process roles below to an older database. One from before `harness_app` still needs `scripts/stop.sh --delete-data`, which erases it.
- **One role per process:** `harness_core` writes orders and the ledger, `harness_api` and `harness_worker` can only read them, and nobody, `harness_app` included, can change `order_events`, `ledger_lines` or `audit_log`. The rights are in migration `0006`. A migration that adds a table grants its rights too. The containers don't use these roles yet: `harness_app` still runs everything and applies the migrations. To let a process use one, as `harness`: `ALTER ROLE harness_api LOGIN PASSWORD '...'`, then set its `DATABASE_URL` and `AUTO_MIGRATE=false`.
- **Four processes, one image:** `api`, `market`, `core` and `worker`. Each one stops and restarts alone, for example `docker compose stop worker`. `market` and `core` are empty for now (issues #67 and #50). Never start a second `core`.
- **The worker runs queued research and the background jobs of the `jobs` table.** For more at once: `docker compose up --detach --scale worker=3`. With no worker, both wait in the queue. A job of a worker that died starts again within a minute.
- **A failed job** stays in the table with its `error`: `SELECT id, attempts, error FROM jobs WHERE status = 'failed'`.
- **Daily prices:** the worker collects them for each source in `DAILY_PRICES`, from 18:00 IST on session days. It looks every 15 minutes, raises `DailyPricesLate` if they are still missing at 08:00, and fills older gaps every session evening. For past sessions: `docker compose exec worker python -m harness_api.worker.backfill nse 2026-01-01 2026-12-18`. `GET /api/v1/data/status` lists what is there and what is missing. The app does not show these prices yet.
- **Logs:** `docker compose logs --follow api market core worker`. Each line is JSON.
- **Database copy:** `docker compose exec -T postgres pg_dump -U harness -Fc harness > harness.dump`
- **Alerts** show in Prometheus only. Sending them needs an Alertmanager, which isn't set up.
- **WorldMonitor** is AGPL-3.0. It runs as a separate stack with its own Redis, is downloaded into `.worldmonitor/`, and is reached over HTTP. After you change a key it uses, edit `.worldmonitor/.env` too and run `scripts/worldmonitor.sh start`.
