# Architecture

How the app is put together on `main`, and where it is going. Code rules are in
[standards.md](standards.md), and the API is in [contract.md](contract.md).

## What runs today

```
browser ──> web app ──> API ──> SQLite (scripts/dev.sh) or PostgreSQL (Docker)
                         │ └──> Redis, when REDIS_URL is set
                         └────> WorldMonitor over HTTP, when it is set up
                 worker ──> same database
```

| Part | Code | What it does |
|---|---|---|
| Web app | `apps/web` | React and Vite. In Docker, nginx serves it and passes `/api` calls on, so the browser sees one origin. With `--https`, Caddy is in front of it |
| API | `apps/api` | FastAPI: login, REST, chat, live analysis as server-sent events, the paper account |
| Worker | `python -m harness_api.worker` | Optional. Runs queued research, which the API does itself unless `RESEARCH_IN_API=false`, and people's goals, which only it runs |
| Backtest processes | `apps/api` | The API runs backtests in separate processes, so they can't slow a request down |
| Metrics | `infra/observability` | Optional Prometheus and Grafana |

## How a request is handled

- **One tool registry.** Market data, backtests, the paper account, analysis, research and world
  news are each a connector that registers tools. The REST API and the chat run the same tools.
- **Chat** is a LangGraph loop over those tools when `GEMINI_API_KEY` is set. Without a key it
  understands simple commands.
- **Research** runs several agents side by side, then a reviewer checks their claims.
- **Live prices** come from a sample feed when the data is made up. With real exchange files there is
  no live provider yet, so the analysis covers the last finished day.

## Paper orders

1. The chat can only draft an order, from what the person typed. The person confirms it.
2. Every order passes the risk limits in `packages/harness`.
3. The account, its events, their outbox rows and the audit row are saved in one transaction.
4. When Redis is set up, saved events are published to the `harness:events` stream, at least once
   each. Nothing in this repo reads that stream yet.

After a start, nothing trades until the books have been compared. If they differ, the account is
halted and says why. No code sends an order to a real broker.

## Packages

Imports go one way: apps use packages, packages use the core. `.importlinter` checks it.

```
apps/api
  └─ analysis | backtest | monitoring | prediction | research
       └─ market
            └─ harness (core)
```

The API uses `analysis`, `monitoring`, `research`, `market` and the core, and runs the alerts itself.
`backtest` and `prediction` have their own tests but the API doesn't use them yet. The backtests in the app come
from the core. Copied open source code is in [`vendor/`](../vendor/README.md).

## Where it is going

Not built yet. The split is so that prices keep moving when the AI is slow, and orders stay safe
when the API is down
([#39](https://github.com/arunkumar201/trading-harness/issues/39)).

| Process | Owns | Copies | May call an AI model |
|---|---|---|---|
| `market` | provider connections, quality flags, bars | 1 per provider | never |
| `core` | trading state, risk, orders, ledger | exactly 1 per account | never |
| `api` | login, REST, WebSocket, chat, alerts (one copy at a time) | many | only in the chat handler |
| `worker` | research, forecasts, backtests, ingestion | many | yes |

Events between them go over Redis Streams
([#40](https://github.com/arunkumar201/trading-harness/issues/40)), and PostgreSQL holds the data
([#38](https://github.com/arunkumar201/trading-harness/issues/38)).
