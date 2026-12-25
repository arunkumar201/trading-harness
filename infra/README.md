# Running the app

You need Docker. To edit code you also need [uv](https://docs.astral.sh/uv/), Node.js 24 and [pnpm](https://pnpm.io/).

| Command | What it does |
|---|---|
| `scripts/setup.sh` | Makes `.env` with local passwords and installs the packages |
| `scripts/start.sh` | Builds and starts everything in Docker. Add `--https`, `--metrics` or `--worldmonitor` |
| `scripts/codespaces.sh` | Does the same in a GitHub Codespace, by itself on each start. See [docs/codespaces.md](../docs/codespaces.md) |
| `scripts/seed.sh` | Loads sample data into the running app, and the recorded sample day into `data/sample-day` |
| `scripts/check.sh` | Checks that the running app works |
| `scripts/trace.sh` | Prints the log of one trace, from every process |
| `scripts/stop.sh` | Stops everything and keeps your data |
| `scripts/halt.sh "reason"` | Stops paper trading when the app or the API is down. See the [runbook](../docs/runbooks/kill-switch.md) |
| `scripts/dev.sh` | Runs the four processes and the web app without Docker, with live reload. Add `--postgres` for a PostgreSQL in Docker instead of a SQLite file |
| `scripts/test.sh` | Runs the tests |
| `scripts/lint.sh` | Checks style and types. Add `--fix` to correct what it can |

No keys are needed to start. `.env.example` lists each one and what it adds.

| Address | What |
|---|---|
| http://localhost:3100 | The app |
| http://localhost:3100/api/openapi.json | API description (OpenAPI), after you sign in |
| http://localhost:3001 | Grafana, with `--metrics` (user `admin`, password in `.env`) |
| https://localhost | The app over HTTPS, with `--https` |
| http://localhost:9090 | Prometheus, with `--metrics` |
| http://localhost:9093 | Alertmanager, with `--metrics`: silence an alert here |
| http://localhost:16686 | Jaeger, the trace viewer, with `--metrics` |
| http://localhost:3000 | WorldMonitor, with `--worldmonitor` |

## WorldMonitor: one real run

The tests use answers made by hand in `apps/api/tests/worldmonitor_answers.json`. On a computer with Docker, from the
repository root:

```bash
scripts/worldmonitor.sh start   # the first data load takes several minutes
uv run --all-packages python -m harness_api.worldmonitor.record
```

The second command saves the real answers in `data/worldmonitor-record/` (never commit them) and replaces the test data
with a cleaned copy: made-up headlines, names, ids and links, and only the fields the app reads. Then:

1. Run `cd apps/api && uv run --all-packages pytest -k "worldmonitor or world"`, read the diff of the test data and commit it.
2. Paste the printed date, both commits and the event counts into the pull request. With the app restarted, say there too
   whether its news page shows the events and the stocks linked to them.
3. A feed with 0 events may use other field names than the app does: compare them with the names it left out.

## HTTPS

`scripts/start.sh --https` puts [Caddy](https://caddyserver.com) in front of the app. It sends http on to https, and gets
and renews its certificate by itself. With no settings the app is at https://localhost and only this computer can open it.

| You have | Set in `.env` |
|---|---|
| A public domain that points at the server, and ports 80 and 443 open | `HTTPS_DOMAIN=trade.example.com` and `HTTPS_BIND_ADDRESS=0.0.0.0` |
| A name or an address on your own network only | The same two, and `HTTPS_CERTIFICATE=internal` |
| A certificate of your own | The first two, `HTTPS_CERTIFICATE=files`, and `HTTPS_CERTIFICATE_DIR` with `fullchain.pem` and `privkey.pem` |

- Add `COMPOSE_PROFILES=https,metrics`, and `scripts/start.sh` and `deploy.sh` start both each time. Leave `BIND_ADDRESS` as it is.
- With `internal`, each browser warns until its computer trusts the server's root certificate:
  `docker compose cp https:/data/caddy/pki/authorities/local/root.crt .`
- After you replace your own certificate: `docker compose restart https`.
- `auto` accepts the terms of Let's Encrypt for you, so read them first: https://letsencrypt.org/repository/. The
  domain's name then shows in public certificate logs.
- It doesn't start: `docker compose logs https`. Another program often has port 80 or 443.

## Good to know

- **Only this computer can open the app.** Sign in with `HARNESS_PASSWORD` from `.env`; scripts send `HARNESS_API_TOKEN`. `scripts/setup.sh` makes both. To let others in, set `BIND_ADDRESS` in `.env`. The web container refuses to start without both.
- **Other computers can sign in over https only.** The login cookie is `Secure` on every address but localhost, so on `http://192.168.1.20:3100` the browser throws it away, and the sign-in page says so. Use `--https`, on your own network too: see [HTTPS](#https).
- **Who is calling:** the API believes the address that the web container gives it, and nobody else's (`TRUSTED_PROXY`). Login tries, chat and backtests are limited for each address. With `--https` the browser's own address arrives, and a forged `X-Forwarded-For` is dropped. Behind a load balancer or CDN too, name it in `HTTPS_TRUSTED_PROXIES`, or everyone counts as one address. The web container also limits all API requests for each address (`WEB_REQUESTS_PER_SECOND`), and takes bodies up to 1 MB. The API takes 64 KB. Docker Desktop also hides the addresses of other computers.
- **E-mail for sign-in links:** set `PUBLIC_URL` and the `SMTP_` settings in `.env`, and links to join or for a new password go by e-mail. The sign-in page then also has "Forgot your password?".
- **Company sign-in:** set `PUBLIC_URL` and `COMPANY_SIGN_IN=true`. An admin then connects Google Workspace, Okta, Microsoft Entra or another OpenID Connect provider under Account > Company sign-in. Keep one admin with a password for when the provider is down. The API must reach the provider directly, without a proxy.
- **People and roles:** `HARNESS_PASSWORD` signs in the owner. To give someone a login of their own, sign in as the owner and make the first admin on the setup screen, or run `docker compose exec api python -m harness_api.auth create-admin`, which asks for a name and a password. An admin adds the others under Account > Users, each with a temporary password that they change at the first sign-in. The Roles screen and `docs/contract.md` say what a viewer, a trader and an admin may do. Set `TWO_STEP_REQUIRED=admins` in `.env` to ask admins for an authenticator app, and set `TWO_STEP_SECRET` before anyone sets one up. If no admin can get in: `docker compose exec api python -m harness_api.auth reset`.
- **Real NSE prices:** a new `.env` has `MARKET_PROVIDER=bhavcopy`: real stocks, with no prices until you load them. Check NSE's terms of use, turn on *NSE daily prices* in Admin > Integrations, and load past days in the Data panel. The worker then loads each new session from 18:00 IST by itself, and looks every 15 minutes until the file is there. One still missing at 08:00 the next day raises `DailyPricesLate`. An older `.env` may still say `synthetic`, which shows made-up companies: change it and run `scripts/start.sh`. `MARKET_SYNC=true` has that switch on until an operator uses it. To bring over prices that `oq sync` saved: `docker compose run --rm api python -m harness_market --import-openquant /data/openquant --out /data/market`. All of it is in the `market-data` volume. Which other files to add, and how to check them, is in [docs/real-data.md](../docs/real-data.md).
- **The stock list:** search reads the NSE and BSE shares that `docker compose exec worker python -m harness_api.listings sync` saves. `--dry-run` shows what would change, and `--file` reads a file that you saved by hand. For a sync each weekday, turn on the integration `stock_list` in Admin > Integrations and tick its terms box.
- **US rates, oil, the rupee and inflation:** put `FRED_API_KEY` in `.env` and run `scripts/openbb.sh`, which installs OpenBB 5 in `.openbb/` and answers this computer only. Restart the app and turn on *OpenBB macro data* in Admin > Integrations. That fits `scripts/dev.sh`. There is no container for it yet, so an app in Docker can't reach it.
- **What a service needs:** the Data screen shows an admin the settings and commands that switch each service on. Everyone else only reads that an admin can do it.
- **Real company announcements:** `docker compose run --rm api oq sync-announcements` loads them, after you check NSE's terms of use. Until then sample prices come with made-up announcements, marked as such, and real prices with none. `ANNOUNCEMENTS_SYNC=true` has the worker load them each session evening.
- **Database roles:** the app signs in as `harness_app`, which reads and writes rows and owns nothing. So a fault in the app can't turn off the row security that keeps customers apart, lift the trigger of an append-only table or drop one. `harness_migrate` owns the database and its tables, and only the `migrate` container has its password: it applies the migrations and ends before the others start. The metrics exporter is `harness_monitor`, and `harness` is the superuser, for backups and repairs. `scripts/start.sh` and `deploy.sh` add what is missing to an older database, hand its tables over to `harness_migrate`, and need nothing from you. A single company on SQLite has none of this. One from before `harness_app` still needs `scripts/stop.sh --delete-data`, which erases it.
- **One role per process:** `harness_core` writes orders and the ledger, `harness_api` and `harness_worker` can only read them, and nobody, `harness_app` included, can change `order_events`, `ledger_lines` or `audit_log`. The rights are in migration `0006`. A migration that adds a table grants its rights too. The containers don't sign in with these yet: `harness_app` has the rights of all three. To let a process use one, as `harness`: `ALTER ROLE harness_api LOGIN PASSWORD '...'`, then set its `DATABASE_URL` and `AUTO_MIGRATE=false`.
- **Four processes, one image:** `api`, `market`, `core` and `worker`. With `--metrics` also `notifier`. Each one stops and restarts alone, for example `docker compose stop worker`. `core` is the only one that writes the paper account. Never start a second `core` or `market`.
- **Live prices** come from `market`, which sends the newest price of each stock over Redis. While it is down, the analysis calls its prices stale. While the exchange is closed, sample prices start again at 10:00 whenever `market` starts. After you restart it then, restart `api` too, or the analysis waits until the sample clock has caught up.
- **The worker runs queued research and the background jobs of the `jobs` table.** For more at once: `docker compose up --detach --scale worker=3`. With no worker, both wait in the queue. A job of a worker that died starts again within a minute.
- **Backtests** run in the worker too, each in a process of its own: `BACKTEST_WORKERS` at once, with the time and memory limits of `.env`. A stopped or killed worker's run starts again from its first day.
- **A failed job** stays in the table with its `error`: `SELECT id, attempts, error FROM jobs WHERE status = 'failed'`.
- **Books:** `core` checks the account on every start and stays stopped when something differs. This prints what differs, with the expected and the stored value, and changes nothing: `docker compose exec core python -m harness_api.core.reconcile --account default-synthetic` (`default-bhavcopy` with real prices, and `org-<id>-…` for a later organisation). Put the wrong row right, then turn trading on again in the app.
- **Daily prices:** the worker collects them for each source in `DAILY_PRICES`, from 18:00 IST on session days. It looks every 15 minutes, raises `DailyPricesLate` if they are still missing at 08:00, and fills older gaps every session evening. For past sessions: `docker compose exec worker python -m harness_api.worker.backfill nse 2026-01-01 2026-12-18`. For `nse` it asks for the splits and bonuses of those days too. `GET /api/v1/data/status` lists what is there and what is missing. The app does not show these prices yet.
- **Forecasts:** from 18:30 IST on session days the worker saves the forecasts of each model in use, before the next session opens. With sample prices the worker trains two models by itself on its first start, which takes a few minutes, and forecasts with them as `shadow` models (`SAMPLE_MODELS=false` turns this off). With real prices no model comes with the app. `python -m harness_api.worker.models` in the worker container lists the models, adds one from `FORECAST_DIR/models`, moves it to `shadow`, `active` or `retired`, and makes an old forecast again. `active` needs a model that passed every check of its test report.
- **Logs:** `docker compose logs --follow api market core worker`. Each line is JSON. `scripts/trace.sh <trace-id>` prints what one request caused, in every process: see [docs/tracing.md](../docs/tracing.md).
- **One customer:** a backup holds the whole server. To take out one organisation, run `docker compose exec api python -m harness_api.customer_file export <address> <file>`, and copy the file somewhere safe: it holds password hashes and all private data. `docker compose run --rm migrate python -m harness_api.customer_file delete <address>` removes a closed organisation for good, `CLOSED_DATA_DAYS` after it was closed. That needs the login that owns the tables, so it doesn't work in `api`. `restore <file>` brings one back, suspended, on the same version of the app. Its rows in the activity log stay after a deletion, and older backups still hold its data until they are removed.
- **Backups:** run `scripts/backup.sh` once. It makes the key, and from then on the `backup` container takes one each day at `BACKUP_AT`, removes old ones, and copies them to `BACKUP_COPY_TO` if you set it. [Backup and restore](../docs/runbooks/restore.md) says how.
- **Price alerts** run in `api` and stay in the database. Files of an older version, `/data/monitoring*.db` in the `market-data` volume, are copied in when `api` first starts and stay as they are. To get them by Telegram, e-mail or webhook too, fill in `HARNESS_NOTIFY_*` in `.env`: that is for the first organisation. An admin of any organisation can also set where its alerts go, under Account > Where alerts go. That needs `ALERT_TARGETS_SECRET`, which `scripts/setup.sh` makes, and for e-mail the mail server of `HARNESS_NOTIFY_EMAIL_*`.
- **What the AI may cost:** each organisation has a budget for each month, from its plan or set by an operator under Account > Organisations. Set `AI_INPUT_USD_PER_MILLION` and `AI_OUTPUT_USD_PER_MILLION` to the real prices of your model, or the budget counts with guesses.
- **Alerts about the servers** need `--metrics`. The `notifier` container logs each one (`docker compose logs notifier`) and sends it to the same `HARNESS_NOTIFY_*` channels, also when the API or the database is down. Nothing here can tell you that the whole server is down: let something outside it open `https://your-domain/healthz` every few minutes. Each one links to its page in [docs/runbooks](../docs/runbooks/README.md), and `scripts/test.sh alerts` tests the rules.
- **Was the audit log changed?** `docker compose exec api python -m harness_api.audit verify` checks every row and prints the first one that doesn't fit. It can run while the app is in use. It can't see a change by someone who removes the trigger and works out every later hash again, so keep a copy of the newest hash somewhere else if that matters to you.
- **WorldMonitor** is AGPL-3.0. It runs as a separate stack with its own Redis, is downloaded into `.worldmonitor/`, and is reached over HTTP. After you change a key it uses, edit `.worldmonitor/.env` too and run `scripts/worldmonitor.sh start`.
