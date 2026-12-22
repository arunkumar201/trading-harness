# Archive: not installed, not used

This is the older full copy of Vibe-Trading, kept from the branches `feat/vibe-trading-import` and
`feat/backtest`. **It contains broker connectors and live order code.** Nothing installs or imports
it: it is not a workspace member, its `pyproject.toml` is renamed and Docker builds leave it out.
Keep it that way. The copy the app uses is `vendor/vibe-trading/`.

---

# Vibe-Trading, copied in

- Source: https://github.com/HKUDS/Vibe-Trading
- Commit: `5dc5c03acc4b36211cf2fcf1e65fe936c71a6ade`
- License: MIT (`LICENSE`, `NOTICE`). `agent/src/factors/zoo/qlib158` is Apache-2.0 (see its `NOTICE`).

The files under `agent/` keep upstream paths and contents, so later updates can be merged:

```sh
git -C Vibe-Trading diff 5dc5c03..<new> -- agent | git apply --3way --directory=vendor/vibe-trading
```

Put behaviour changes in our own packages, not here. If a change here can't be avoided, list it below.

## Use

```sh
uv pip install -e vendor/vibe-trading          # backtest engines and data loaders
uv pip install -e 'vendor/vibe-trading[full]'  # everything upstream installs
```

Top-level package names are upstream's: `backtest`, `src`, `cli`, `vibe_trading`.
`upstream-pyproject.toml` is upstream's own file, for reference.

## Left out

| What | Why |
|---|---|
| `desktop/`, `frontend/`, docs, images, Docker and release files | This product has its own app and web |
| `agent/src/trading/` (except `credentials.py`), `agent/src/live/` | Broker connectors and live order code. This repo can't place a real order |
| `agent/src/portfolio/` | Broker account view; needs the connectors |
| `agent/src/api/{connection,portfolio,live}_routes.py` | Routes over the above |
| `agent/src/tools/{portfolio_tool,trading_connector_tool,trading_read_pages,propose_mandate_tool}.py` | Agent tools over the above |
| `agent/backtest/loaders/longbridge.py` | Needs a broker SDK connector |
| Fonts and images (`*.ttf` and similar) | 20 MB of CJK font; PDF reports in Chinese need it |
| Most of `agent/tests/` and `agent/evals/` | Only the backtest, engine and India tests are copied |

## What no longer works because of this

- `src.personal.{combined,comparison,portfolio,service}`, `src.tools.paper_account_tool` and
  `src.api.paper_trade_routes` import `src.portfolio` and fail to import.
- The `india_broker` loader (Zerodha, Shoonya, Dhan market data) reports itself unavailable.
  A read-only data adapter for those brokers has to be written on our side.

## Changes we made

- `agent/src/trading/__init__.py` is an empty stub.
- `pyproject.toml`, this file, and a smaller dependency list for the base install.
- Removed tests that need the left-out code: `test_india_account_reads.py`, `test_india_mandate.py`,
  `test_india_broker_loader.py`, `test_grounding_backtest_outputs.py`.

## Test

```sh
cd vendor/vibe-trading/agent && python -m pytest tests
```

## Before using numbers from it

Money is float, charges are fixed defaults, and India uses one 20% circuit band. Use it for research.
The paper ledger and the dated charges live in our own packages.
