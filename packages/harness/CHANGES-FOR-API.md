# Harness changes the API needs to know about

Temporary file. The lead deletes it.

## Unchanged

`PaperAccount(provider, starting_cash, limits, costs=, slippage_bps=)`, `.provider`, `.limits`, `place_order(ticket)`,
`cancel_order(id)`, `snapshot()`, `refresh()`, `to_state()`, `from_state(state, provider)`, `restore(state)`,
`PaperConnector.read / change / account`, and the imports of `RiskLimits, OrderTicket, OrderView, AccountSnapshot, PositionView`
from `harness.paper`. Each saved order still has the contract `status` next to the new internal `state`.

## Breaks

1. **Resume needs a person.** `set_kill_switch(False, reason, operator="...")`: without `operator` and `reason` it raises
   `ToolError`. It also raises while this session's loss is over the limit, or while the books don't reconcile.
   `set_kill_switch(True, reason)` works as before, and works when prices can't be read.
2. **`place_paper_order` is gone** from `PaperConnector`. `draft_paper_order` (effect `simulate`) takes an `OrderTicket` and
   returns `data = {"draft": {"ticket", "estimated_value", "estimated_charges"}}`. Add `id` and `expires_at`. An order that
   would be refused raises `OrderRefused(ToolError)` with `.code`; its text is the plain sentence. It uses `self.read(...)`.
3. **Prices must be fresh by the clock.** A provider whose newest session is more than `limits.max_price_age_sessions` (1)
   weekday sessions behind gets `PRICE_STALE`. Tests with a fixed end date must pass a clock: `harness.testing.SessionClock(provider)`
   follows the provider and keeps orders one second apart. `api_support.PROVIDER` ends on 2026-12-18, so it goes stale.
4. Default limits now refuse limit prices over 10% from the last close, prices off the 0.05 tick, and more than 5 orders in one
   second (cancels are never limited).
5. A known stock with no price in the newest session is now a refused order (`NOT_TRADABLE`), not a `ToolError`.
   An unknown symbol still raises `UnknownSymbol`.
6. The `audit=` argument and `.audit` are gone. Domain events replace them.

## New on PaperAccount

```python
PaperAccount(..., account_id="paper", clock=utc_now, calendar=None)
PaperAccount.from_state(state, provider, *, account_id=None, clock=utc_now, calendar=None)
place_order(ticket, *, strategy_id=None)       # strategy_id only for automatic orders, never from a request body
preview(ticket, *, strategy_id=None) -> OrderPreview  # allowed, reason_code, reason, estimated_price/value/charges, limits_version
set_trading_state("ACTIVE"|"REDUCING"|"HALTED", *, operator, reason) -> AccountSnapshot
set_limits(limits, *, operator, reason) -> RiskLimits   # version is set to the old one plus 1
resume_strategy(strategy_id, *, operator, reason)
trading_state, pending_events, ledger          # read-only properties
reconcile() -> list[Difference]                # empty when the books agree
correct(postings, *, operator, reason)         # balanced correcting entry
rebuild_from_ledger(*, operator, reason) -> list[Difference]
drain_events() -> list[DomainEvent]            # id, sequence, type, at, account_id, payload (JSON-safe)
```

- **Pass your own `account_id`.** Order and event ids are derived from it and a saved counter, so two accounts with one id clash.
- **Reads make events too.** A `snapshot()` can move the account to a new session and fill waiting
  orders, so drain on every path that saves, not only on orders.
- **Events:** call `drain_events()` right after `change(account)` and store them in the same transaction as `to_state()`.
  `from_state` gives none when the books are clean. If a save loses the version race, throw the events away with the account.
  Event `id` is unique, so use it as the outbox key.
- `from_state` reads version 1 and version 2, and `to_state` writes version 2.
- `from_state` reads no prices, so a stop or a cancel works when the price source is down. `PaperAccount(provider)` does read them.
- Loaded books that don't match put the account in `HALTED` with a `TradingStateChanged` event, so save after loading.
- `operator` must come from the logged-in session, never from chat or a tool.

## New JSON fields

- `OrderView`: `reason_code`, `limits_version`, `strategy_id` (all can be null).
- `AccountSnapshot`: `trading_state`, `trading_state_reason`. `kill_switch.engaged` is true exactly when the state is `HALTED`.
- `RiskLimits`: `version`, `max_quantity`, `price_collar_pct`, `circuit_band_pct`, `tick_size`, `max_sector_pct`,
  `max_gross_exposure_pct`, `max_drawdown_pct`, `max_orders_per_second`, `max_auto_fills_per_strategy`,
  `max_price_age_sessions`, `instrument_rules`.

Event types: `OrderDenied`, `OrderAccepted`, `OrderTriggered`, `OrderFilled` (carries the ledger `entry`), `OrderCanceled`,
`TradingStateChanged`, `LimitsChanged`, `SessionStarted`, `StrategyPaused`, `StrategyResumed`, `LedgerCorrected`, `BooksRebuilt`.
Order events carry `payload.order`, the same shape as in `to_state()["orders"]`. Denial codes: `harness.risk.ReasonCode`.
