# Vibe-Trading, the parts we use

- Source: https://github.com/HKUDS/Vibe-Trading
- Commit: `5dc5c03acc4b36211cf2fcf1e65fe936c71a6ade`
- License: MIT (`LICENSE`, `NOTICE`; both are upstream's files, unchanged, so `NOTICE` also names
  parts that were not copied).

Copied: the India equity engine (`backtest/engines/india_equity.py` and its base), metrics,
validation, the Yahoo loader, and the modules these import. File paths are upstream's, so a later
change can be applied with:

```sh
git -C Vibe-Trading diff 5dc5c03..<new> -- <file> | git apply --3way --directory=vendor/vibe-trading
```

Everything else is left out: the agent, API, CLI, web and desktop apps, other markets, broker
connectors, live order code, MCP server settings, skills, factors (see `vendor/vibe-factors`).

## Changes we made

- `agent/src/config/__init__.py` and `agent/src/tools/__init__.py` are stubs. Upstream's load the
  agent, its MCP servers (broker ones included) and its tool registry.
- Own `pyproject.toml` with only the packages these files use.
- Tests moved from `agent/tests/` to `tests/`, so `scripts/test.sh vendor` finds them, and
  `tests/conftest.py` points at `agent/` from there.
- Tests: only those for the India engine, metrics and validation. Removed from them:
  `TestRouting` (needs the runner and other markets) and
  `test_unmeasurable_monte_carlo_has_no_numeric_result` (needs upstream's `evals/`).

Not everything that is here works: `validation.main` (a command line entry) and replay-only paths in
`backtest/engines/base.py` import modules that were left out.

## Test

```sh
scripts/test.sh vendor
cd vendor/vibe-trading && uv run --locked --all-packages pytest
```

## Before using numbers from the India engine

Money is float, charges are fixed defaults, and every stock gets one 20% circuit band. Use it for
research. The paper account, dated charges and dated bands are in our own packages.
