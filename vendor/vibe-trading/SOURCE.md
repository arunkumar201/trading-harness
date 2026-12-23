# Vibe-Trading, the parts we use

License: MIT
Source: https://github.com/HKUDS/Vibe-Trading
Commit: `5dc5c03acc4b36211cf2fcf1e65fe936c71a6ade`

Copied on 22 December 2026 from upstream's `agent/` folder, then cut to NSE and BSE.
`LICENSE` and `NOTICE` are upstream's files, unchanged, so `NOTICE` also names parts that were
not copied.

## Folders

- `agent/backtest/`: the India equity engine and its base, metrics, validation, the Yahoo loader
  and the modules these import.
- `agent/src/`: `quantlib/risk.py` and two helpers under `utils/`.
- `tests/`: upstream's tests for the engine, metrics and validation, moved from `agent/tests/`, and
  our `test_nse_bse_only.py`.

File paths are upstream's, so a later change can be applied with the command below. Files we cut
down will need the change merged by hand.

```sh
git -C Vibe-Trading diff 5dc5c03..<new> -- <file> | git apply --3way --directory=vendor/vibe-trading
```

## Left out, and why

| What | Why |
|---|---|
| `agent/src/trading/`, `agent/src/live/`, shell and file tools, MCP server settings | They can reach a real broker or run shell commands |
| `agent/src/config/`, `agent/src/tools/` | Broker settings, keys for other markets, and file rules for the agent |
| Other engines, their market hooks and symbol routing | We trade only NSE and BSE |
| Every loader except Yahoo, the loader registry and `agent/src/data_gateway/` | Other markets, and routes for them |
| Tushare fundamentals and RSSHub events | Outside services with no sample-data version |
| Agent, API, CLI, web and desktop apps, chat channels, skills | Out of scope |
| Factors | A copy is in `vendor/vibe-factors` |

## Changes we made

- `backtest/engines/india_equity.py`: the circuit-band check moved here from `china_a.py`.
- `backtest/engines/base.py`: no Tushare or RSSHub enrichment, no detection of other markets.
- `backtest/metrics.py`: annualisation is always 252 sessions of 375 minutes.
- `backtest/benchmark.py`: the only default benchmark is `^NSEI`, fetched through the Yahoo loader.
- `backtest/loaders/yahoo_loader.py`: takes `.NS`, `.BO` and India index symbols, skips all others.
- `backtest/loaders/yahoo_client.py`, `_http.py`: only the chart request.
- `backtest/loaders/base.py`: rupee quotes only, India clock for intraday bars, cache settings read
  straight from the environment.
- `backtest/frozen.py`: no reader for replay price files.
- `src/quantlib/__init__.py`: names only the module that was copied.
- `pyproject.toml`: only the packages these files use.
- Tests: fixtures for the removed modules are gone, annualisation is checked for India only, and
  one test uses the India engine where it used the China one. `TestRouting` and
  `test_unmeasurable_monte_carlo_has_no_numeric_result` were removed earlier.

Not everything that is here works: `validation.main` (a command line entry) and replay-only paths in
`backtest/engines/base.py` import modules that were left out. A signal class named `SignalEngine`
takes one of those paths, so give yours another name.

## Test

```sh
scripts/test.sh vendor
cd vendor/vibe-trading && uv run --locked --all-packages pytest
```

## Before using numbers from the India engine

Money is float, charges are fixed defaults, and every stock gets one 20% circuit band. Use it for
research, through `harness_backtest.india_engine`. The paper account, dated charges and dated bands
are in our own packages.

## Files
- `.gitignore`
- `LICENSE`
- `NOTICE`
- `agent/backtest/__init__.py`
- `agent/backtest/benchmark.py`
- `agent/backtest/constraints.py`
- `agent/backtest/engines/__init__.py`
- `agent/backtest/engines/base.py`
- `agent/backtest/engines/india_equity.py`
- `agent/backtest/frozen.py`
- `agent/backtest/loaders/__init__.py`
- `agent/backtest/loaders/_http.py`
- `agent/backtest/loaders/acquisition.py`
- `agent/backtest/loaders/base.py`
- `agent/backtest/loaders/yahoo_client.py`
- `agent/backtest/loaders/yahoo_loader.py`
- `agent/backtest/metric_keys.py`
- `agent/backtest/metrics.py`
- `agent/backtest/models.py`
- `agent/backtest/rebalance_mask.py`
- `agent/backtest/rebalance_notes.py`
- `agent/backtest/risk_xray.py`
- `agent/backtest/risk_xray_drawdowns.py`
- `agent/backtest/run_card.py`
- `agent/backtest/validation.py`
- `agent/src/__init__.py`
- `agent/src/quantlib/__init__.py`
- `agent/src/quantlib/risk.py`
- `agent/src/utils/file_hash.py`
- `agent/src/utils/json_values.py`
- `agent/src/utils/numeric.py`
- `pyproject.toml`
- `tests/__init__.py`
- `tests/conftest.py`
- `tests/test_engine_metrics_json.py`
- `tests/test_india_equity_engine.py`
- `tests/test_metrics.py`
- `tests/test_metrics_calc_integer_index.py`
- `tests/test_metrics_degenerate_dispersion.py`
- `tests/test_metrics_inf_zero_equity.py`
- `tests/test_metrics_sortino.py`
- `tests/test_metrics_tail_shape.py`
- `tests/test_metrics_tracking_error.py`
- `tests/test_nse_bse_only.py`
- `tests/test_run_card_structured_metrics.py`
- `tests/test_validation.py`
- `tests/test_validation_degenerate_sharpe.py`
- `tests/test_validation_entry_times.py`
- `tests/test_validation_initial_capital.py`
- `tests/test_validation_missing_equity.py`
- `tests/test_validation_window_boundaries.py`
