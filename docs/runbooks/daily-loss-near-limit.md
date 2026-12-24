# DailyLossNearLimit

## What it means

A paper account has used 80% or more of the money it may lose in one session (`max_daily_loss`). With several
organisations, the number is that of the account nearest to its limit. Trading goes on until 100%. Then `core` cancels
the waiting orders of that account and stops its trading by itself.

`core` values the shares at the daily closes. So the number changes when the closes of a new session arrive or an order
fills, not with each live price. The closes can also take an account past 100% in one step.

## First check

```bash
docker compose exec -T prometheus promtool query instant http://localhost:9090 core_daily_loss_used_ratio
docker compose exec -T postgres psql -U harness -d harness -c \
  "SELECT id, state->>'session' AS session, state->'trading_state'->>'state' AS trading,
     (state->>'day_start_equity')::numeric - (state->>'cash')::numeric - (SELECT coalesce(sum((p.value->>'quantity')::numeric
       * (p.value->>'last_price')::numeric), 0) FROM jsonb_each(state::jsonb->'positions') p) AS loss,
     state->'limits'->>'max_daily_loss' AS most
   FROM paper_accounts ORDER BY 4 DESC LIMIT 20"
```

The second shows which account it is: `default-…` is the first organisation's, `org-<id>-…` that of a later one.
`trading` is `HALTED` when the account is stopped already. Then look at its positions in the app: a wrong price can look
like a loss.

## Make it safe

Decide with the owner of the account. To stop it, somebody of that organisation signs in and presses **Stop trading**.
To stop every account at once:

```bash
scripts/halt.sh "daily loss near its limit"
```

Neither sells anything: the positions stay, and the loss can still grow. Don't raise the limit to end the alert.

## End it

The count starts again with the next session, and the alert ends then. It ends earlier if the prices recover.

- Stopped by `core` at 100%: trading can go to reducing now, and to active only in the next session. Active takes an
  admin who has just signed in.
- Stopped with `scripts/halt.sh`: see [the kill switch](kill-switch.md).
- A wrong price: find where it came from before anybody trades on it. See [DailyPricesLate](daily-prices-late.md) for
  how prices get in.
