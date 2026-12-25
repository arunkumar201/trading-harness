# Copied open source code

This folder holds code copied from permissively licensed projects. Keep it close to the
original: put behaviour changes in `packages/harness`, not here. If a change here can't be
avoided, mark it in the file and list it below.

| Folder | Source | Commit | License | What we use it for |
|---|---|---|---|---|
| `openquant/oq-core` | [revorhq/openquant](https://github.com/revorhq/openquant) `packages/oq-core` | `3f8aa2237b6aa68365cd0ec1fc63cc74f9b42cce` | Apache-2.0 | NSE calendar |
| `openquant/oq-data` | same, `packages/oq-data` | same | Apache-2.0 | NSE end-of-day files, Parquet store, corporate actions, announcements |
| `openquant/oq-backtest` | same, `packages/oq-backtest` | same | Apache-2.0 | Metrics and slippage. Its engine and charges only check ours, in tests |
| `openquant/oq-broker` | same, `packages/oq-broker` | same | Apache-2.0 | Nothing: paper trading, the audit log and the kill switch are our own |
| `vibe-factors` | [HKUDS/Vibe-Trading](https://github.com/HKUDS/Vibe-Trading) `agent/src/factors` | `5dc5c03acc4b36211cf2fcf1e65fe936c71a6ade` | MIT; `zoo/qlib158` follows Microsoft Qlib, also MIT (`LICENSE-QLIB` there; its file headers wrongly say Apache-2.0) | Factor operators, IC analysis, Alpha158 features |
| `daily-stock-analysis` | [ZhuLinsen/daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis) `src/core/candlestick_patterns.py`, `src/schemas/decision_scale.py` | `374cca796740bf75b098c72f5caf2db373a041c6` | MIT | Candlestick patterns and score bands for `packages/analysis` |
| `vibe-trading` | same, parts of `agent/backtest` and `agent/src` (see its `SOURCE.md`) | `5dc5c03acc4b36211cf2fcf1e65fe936c71a6ade` | MIT | Metrics and validation for backtest reports. The Yahoo loader is behind `VibeSource` in `packages/market`, which the app does not call. The India equity engine is not used. NSE and BSE only |

Each folder keeps the upstream `LICENSE` and `NOTICE`.

## Changes we made

- **oq-broker:** removed `adapters.py` and its test, and its exports in `__init__.py`. Those are
  the live broker connections (Zerodha, Dhan, Upstox, Fyers). This repo has no way to place a real order.
- **vibe-factors:** `base.py`, `_backend.py` and `factor_analysis_core.py` (now `analysis.py`) moved to a
  package named `vibe_factors`, with imports renamed. `_backend.py` reads its switch from the environment.
  New files: `pyproject.toml`, `__init__.py`.

- **daily-stock-analysis:** no changes. New files: `pyproject.toml`, `__init__.py`, `py.typed`.
  Its scoring rules are ported to English in `packages/analysis`.

- **vibe-trading:** cut to NSE and BSE. Other engines, loaders, market routing, settings, the data
  gateway and the config and tools packages are removed. The list of edited files is in its
  `SOURCE.md`. The monthly returns and drawdown tables of its web app are in
  `apps/web/src/vendor/vibe-trading/tearsheet.ts`, with the changes named at the top of the file.

## Known problems in the copied code

We found these while reading it. Our own code works around the ones marked with a star; each of
the others has a GitHub issue.

- \* `oq_core.calendar` has no NSE holidays after 2025 and treats every later weekday as open.
- \* `oq_broker.paper` takes no charges, never checks for enough cash, fills stop orders without waiting
  for the trigger, never fills a resting limit order later, lets you sell delivery shares you don't
  hold, and doesn't lower holdings when you sell.
- \* `oq_data.bhavcopy` switches to the newer NSE file format in July 2020, four years early, so its
  addresses for July 2020 to July 2024 are wrong. `harness_market` downloads the files itself, with the
  date from NSE circular 62424 (8 July 2024). Don't use `oq sync` for those years.
- `oq_backtest.costs.TaxConfig` holds capital gains rates from before the July 2024 budget.

## Zelvara chat UI

`apps/web/src/features/chat` (`runtime.ts`, `thread.tsx`, `tool-group.tsx`, `tool-row.tsx`,
`markdown-view.tsx`, `message-queue.tsx`, and the composer, bubble and action styles) is adapted from `apps/web/src/components/chat-core` and
`components/assistant-ui` of [zelvara-agentic-platform](https://github.com/arunkumar201/zelvara-agentic-platform),
commit `6c069573e750d2d006ecae700ade3d6821d1da57`, Apache-2.0. Its license is in
`apps/web/src/vendor/zelvara/`. It was rewritten for our stream and our tool cards.
