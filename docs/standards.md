# Standards

The rules every person and every agent follows in this repo. CI enforces the ones a tool can check.

## Where things go

| Folder | What it holds | It may import |
|---|---|---|
| `apps/api` | FastAPI: routes, login, chat, database, background worker | any package |
| `apps/web` | React and Vite workspace. Talks to the API over HTTP only | nothing in Python |
| `packages/harness` | Core types, market data, backtests, paper trading, risk limits, tools | nothing of ours |
| `packages/market` | Instruments, exchange files, live bars, corporate actions, price quality | `harness` |
| `packages/analysis` | Real-time analysis and scoring of shares | `harness`, `market` |
| `packages/backtest` | Backtest engine on the paper trading order code, charges, lookahead check | `harness` |
| `packages/prediction` | Forecast models | `harness` |
| `packages/monitoring` | Alerts, forecast tracking, audit log, metrics | `harness` |
| `packages/research` | Research agents and news matching | `harness` |
| `vendor` | Code copied from other projects, each with its license and notice | nothing of ours |
| `infra` | Dockerfiles, nginx, Prometheus, Grafana, WorldMonitor settings | |
| `scripts` | The commands people run | |
| `docs` | Plans, the API contract and these rules | |

- A package never imports an app, and packages never import each other's private modules (names that start with `_`).
- A new outside service is a new adapter behind the existing interface, with a sample-data version beside it.
- An operator can turn such a service off, for every customer at once. Describe it in one file in `apps/api/src/harness_api/integrations/catalogue/`, and put its screen, if it has one, in `apps/web/src/integrations/<id>/`. `integrations/spec.py` says what the file holds.
- One file does one job. Split it when you need the word "and" to say what it does.
- Tests sit in a `tests` folder next to the code they test. Web tests sit beside the component.

## Rules that protect money

1. Live trading is off unless the operator sets `BROKER_ORDERS`. A real broker is reached only through `harness.brokers`,
   and an order only through `harness_api/broker_orders.py`: a limit order for whole shares that a person confirms, checked
   against the kill switch and the limits, sent once and never again. No agent, tool or goal can reach it.
2. Every paper order passes the risk limits in code. An AI model can ask for an order, never skip a limit.
3. Prices, money and quantities in orders and ledgers use `Decimal` or whole paise, never `float`.
4. Times carry a timezone. Store UTC, show IST, and take trading days from the exchange calendar.
5. A backtest only sees data that existed at that moment.
6. Sample and stale data are marked in the API and on the screen.
7. The path that handles live prices makes no AI call and no blocking call.

## Python

- Python 3.13 in Docker and CI, managed with uv. One `uv.lock` at the root covers every package.
- `ruff` formats and lints, and `mypy` runs in strict mode. Explain an ignore on the same line.
- Validate everything that comes from outside with Pydantic, at the edge. Inside, trust the types.
- Set a timeout on every network call. Retry only what is safe to repeat, and give jobs and orders an id so that a repeat does nothing.
- Settings come from environment variables, through one settings class per app.

## Web

- TypeScript in strict mode, without `any`.
- Server data lives in TanStack Query, and shared screen state in Zustand. Don't copy one into the other.
- Everything in the bundle is public. No key goes in the web app or in a `VITE_` variable.

## Code from open source projects

Copying a good open source project and building on it is the normal way to work here.

- It goes in `vendor/<project>/`, with its `LICENSE` and `NOTICE`, and a row in `vendor/README.md` with the source, the commit and what we changed.
- MIT, BSD and Apache-2.0 only. CI refuses GPL and AGPL. Such a project runs as its own service, as WorldMonitor does.
- Our formatter, linter and type checks skip `vendor/`, so the copy stays easy to compare with the original. Its own tests still run.
- Put our changes in `packages/`, around the copy. If you must edit the copy, list the edit in `vendor/README.md`.
- Read it before you copy it. Remove anything that can place a real order or send data somewhere.

## Security

- Secrets live in `.env` only. Never put one in code, logs, a test or an image.
- Add each new setting to `.env.example` with what it is for and whether it is required. The app must still start without it.
- News, web pages and model output are untrusted text. They never decide what code runs or which order is placed.
- Pin Docker images and GitHub Actions to an exact version.

## Customers

One installation can hold several organisations, and none may see another's rows.

- Every new table says whose rows it has. A customer's: its class takes the `Tenant` mixin and its migration calls `isolate`
  (`harness_api/migrations/isolation.py`). The same for everyone: its name goes in `SHARED` (`harness_api/tenancy.py`). A test fails on neither.
- Never filter by an organisation from a request. The session gives it, and `tenancy` adds it to every query.
- Every call to an AI model goes through the model that `services.py` builds, so that the organisation's monthly budget counts it.
- Work without a caller, such as a job, runs inside `acting_as(Caller(organisation_id=...))` of whoever it is for.
- An answer with a customer's data goes in no shared cache, unless the key has the organisation in it.

## Logs and metrics

- Write logs as one JSON object per line to stdout: `event` is a fixed name such as `order_rejected`, and details are separate fields.
- Name metrics `<area>_<what>_<unit>`, with `_total` for counters and `_seconds` for times.
- Metric labels take a small fixed set of values. Never use a symbol, a user or a raw path.

## Before you push

```bash
scripts/lint.sh --fix
scripts/test.sh
```

- Work on your own branch and change only the folders your task owns.
- A change in behaviour comes with a test that fails without it.
- Never skip or weaken a test to make CI pass.
- Change `docs/contract.md` in the same commit as the API it describes.
