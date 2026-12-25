# harness-monitoring

Alerts, and a record of every forecast against what really happened. It never places, changes or
cancels a trade.

## Try it

```bash
cd packages/monitoring
uv run pytest            # no keys, no internet
uv run pytest -m latency -s   # prints the timing of the alert path
uv run python -m harness_monitoring.ops.audit verify var/monitoring.db   # was the audit log changed?
```

## Use it

```python
from harness_monitoring.harness_bridge import HarnessCalendar, MonitoringConnector, ProviderHistory
from harness_monitoring.notify.settings import NotifySettings
from harness_monitoring.service import MonitoringService

service = MonitoringService(
    "var/monitoring.db", HarnessCalendar(calendar), ProviderHistory(provider)
)
registry.register(MonitoringConnector(service))  # chat and API tools

background = asyncio.create_task(service.run(stop))  # sending, bar closes, scoring
service.on_quote(quote)  # each live price, on the same event loop
service.on_event(event)  # each news item or filing; raises if it can't be saved: send it again
service.on_account(account_day)  # after each change in the account's value, for daily_loss alerts
service.on_forecast(update)  # each new forecast beside the one before, for forecast_change alerts
service.record_forecast(record, actor="prediction")

async with service.inbox.subscribe(after_seq=last_seen) as items:  # WebSocket or SSE
    async for item in items:
        ...

await service.health.readiness()  # for /readyz
service.metrics.render()  # for /metrics, Prometheus text
```

- Convert prices to `types.Quote` and news to `types.MarketEvent`. Instruments look like `NSE:RELIANCE`.
- Quotes need the feed's own update time in `exchange_ts`. A feed that repeats an old last-trade time
  is judged stale.
- `predictions.forecast_from_prediction(forecast.model_dump(mode="json"), calendar,
  rejection_reason=...)` turns a forecast of `packages/prediction` into a record. Save the ones the
  ranking dropped too, with the reason.
- `notify.settings.NotifySettings(...).describe_missing()` lists what each outside channel needs.

## Where things are

| Folder | What it does |
|---|---|
| `alerts/` | Rules, the check on each quote (`gate`), bars, indicators, and the engine |
| `forecasts/` | The append-only record, scoring against real prices, scorecards, thesis checks |
| `notify/` | Outbox, dispatcher, and the channels: in-app, Telegram, email, web push, webhook |
| `ops/` | Audit log, health checks, metrics |
| `tools.py` | Every tool the chat and the API can call |
| `service.py` | Wires it all together |
| `daily.py` | Checks price and volume rules once, on a day's closing prices |

## In the app

`apps/api/src/harness_api/alerts.py` runs the service in the API process, on an event loop of its own,
and feeds it live prices. It passes `not_fed` for what it has no feed for, such as live prices, and
`create_alert` refuses alerts on those. `alert_events.py` beside it feeds announcements, news and the
day's loss, on the same event loop and only in the process whose turn it is. It asks
`service.seen.new(source, ids)` which events are new, and tells `service.seen.handled` once they are
done. An alert made without `channels` goes to the inbox and every channel that is set up.

With real daily prices there are no live ones. Then the worker runs `daily.DayCheck` on the same file
each evening (`worker/jobs/daily_alerts.py`), and the service in the API sends what fired. Such an app
passes `closes_only=True` to the connector and `live_prices=False` to the service. A close counts until
the next session opens, and a day that is checked again fires nothing more.

## Alerts

| Trigger | Fires when |
|---|---|
| `price_level` | the price is at or beyond a level, or crosses it: up, down or either way |
| `percent_move` | it moved by a percentage from the previous close, or inside a window of 10 s to 1 h |
| `volume_jump` | the current bar's volume is a multiple of today's recent average; with `1d`, the day's volume of the last sessions' |
| `indicator` | RSI, SMA, EMA, MACD histogram or a Bollinger band is past its limit or crosses it, judged only when a bar closes |
| `event` | an announcement or news matches the kinds, tags, whole words, severity or stock you gave |
| `stale_feed` | the market is open and no price has come for longer than your limit, 30 s to 1 h |
| `daily_loss` | the day's loss is 80% (or your share) of the daily loss limit; once a session |
| `forecast_change` | a new forecast turns from rise to fall or back, or its chance of a gain moved by 10 points (or yours) from the same model's one before |

`quiet` (`start` and `end`, in IST) keeps an alert to the in-app inbox inside that window, unless it
is `critical`. Nothing is sent to the other channels later. When the price or the news speaks
against a saved forecast, the thesis check says so once, without a rule.

`message` is the person's own text, first in what is sent. `alerts/message.py` fills in placeholders such
as `{{ticker}}` and `{{price}}`, and refuses one that the trigger has no figure for.

- **Once per occurrence.** A rule fires, then waits until the condition has clearly ended. The firing,
  the rule's state, the notification and the audit entry are saved in one transaction, and the
  database refuses the same occurrence twice.
- **Quiet when unsure.** Stale, late, repeated, future and impossible prices are dropped and counted.
  So are prices outside market hours, on holidays, and in a year the calendar can't answer for.
  After a hole in the data, volume and indicators start over.
- **Sample data** is marked `[SAMPLE]` and never uses up an alert that waits for real prices.
- If prices stop, the `price_feed` health check says so.

## Webhook

Each alert is posted as JSON to one `https` address of yours. It is off until
`HARNESS_NOTIFY_WEBHOOK_ENABLED`, `_URL` and `_SIGNING_KEY` are all set. The app that creates the
service passes `WebhookChannel(settings.webhook, SystemClock())` in `channels`. Give it the real time
even when the service runs on a sample clock: receivers refuse an old signature.

- **Signed** as in [Standard Webhooks](https://www.standardwebhooks.com), so its libraries can check
  the `webhook-id`, `webhook-timestamp` and `webhook-signature` headers.
- **Repeats** have the same `webhook-id`. Drop an id that you have already seen. A crash during a send
  causes at most one repeat.
- **Public addresses only.** A name that leads to a private, local or link-local address is refused,
  and so is a redirect. The alert is then given up, and the `deliveries` health check says so.
- **5 seconds** for the whole send. Errors of the server (5xx), 408, 429 and lost connections are tried
  again; any other answer than 2xx is given up.
- `title` and `body` are plain text and can quote news headlines. Escape them before you show them.
- It connects directly, not through a proxy, and doesn't speak the formats of Slack or Discord.

## Forecast record

- A forecast is saved before its horizon ends or not at all. The database refuses edits and deletes,
  and each row is chained to the one before it by a hash.
- One saved late, when part of the move could be seen, is kept but left out of the scores.
- With `entry="next_open"` scoring follows the prediction engine's rules: buy at the next open, sell at
  the target close. A stock locked at its limit can't be traded that day.
- The scorecard gives the hit rate with a 95% range, Brier score, calibration, drawdown, results by
  market regime, and accepted against rejected. It says when there are too few forecasts to judge.
- Missing prices are never guessed. Those forecasts wait, then count as unresolved. They are tried
  again once a day, and the scorecard warns while any is left out.

## Can a model still be trusted?

After scoring, each model gets a state for each horizon, judged on its newest results: the last 20
horizons, which is 20 target days for 1 session and 100 for 5. Real and sample data are kept apart.

| State | Means |
|---|---|
| `watch` | fewer than 30 results or 10 horizons, or no better than always saying the base rate |
| `healthy` | a better Brier score than that, and higher chances went with higher returns |
| `stop_using` | a worse Brier score than that, by more than chance explains |

- Turning to `stop_using` sends one warning and writes an audit entry. The model stays stopped until
  a person calls `service.models.allow_again(key, person=..., reason=...)`. No tool can do it.
  Afterwards only sessions that end later count.
- `service.models.may_use(ModelKey(model_id, horizon))` answers the code that picks a model.
  Nothing asks it yet: `packages/prediction` can't import this package, so the app has to join them.
- `list_model_states` shows every state. `get_forecast_scorecard` has the numbers of today.

## Limits

- A model whose chances all stay close to the base rate can turn random and only reach `watch`:
  its Brier score hardly changes. Long horizons are slow too: 20 sessions need 200 target days.
- Run one live engine per storage. Open the others with `standby=True`, and call `take_over()` once
  it is their turn, and `stand_by()` when it is over. The app decides that with a lock or a lease.
- `db.py` is SQLite, for one machine. Several servers need another `Storage`. The app has one for
  PostgreSQL in `apps/api/src/harness_api/alert_storage.py`, and gives it as the first argument.
- Prices during an outage are never seen, so a level that was touched only then doesn't fire.
- Thesis checks allow for the splits and bonuses that the price source has on record. A price that
  jumps more than 15 percent past a limit first marks the forecast weakened. It is marked broken
  only if it is still there a session later and the source, which keeps such a record, shows no
  split or bonus. A smaller jump from a bonus that isn't on record yet still reads as a fall.
- Price-level alerts don't know about splits and bonuses. They still fire, and on a very large jump
  say that it may be one. Update them on the ex-date.
- BSE forecasts stay unresolved: the app's price provider has NSE symbols only.
- Outside channels deliver at least once: a send that timed out may arrive twice.
- A delisted stock stays unresolved, because nothing here knows what its holders received.
  `packages/prediction` assumes a loss there, so its test results can differ from these scores.
- On unadjusted history, a real overnight move above 20 percent looks like a split, so it stays
  unresolved. Use adjusted history to score it.
- The web push channel has no sender yet. It needs a tested encryption library.
- Real Telegram, mail, push and webhook servers, a real price feed and real NSE holidays haven't been tried.
