# Turning on real data

One service at a time, so that a failure points at one thing. No key is needed for the app to run, and paper trading
stays paper trading with every one of them.

Put keys only in `.env` on the server, never in an issue, a pull request, a chat or a commit. If one gets out, revoke it
where you made it and make a new one.

## Check the keys

```bash
scripts/check-keys.sh
```

It makes one call for each key, which only reads: no message, order or setting is made or changed. It needs `python3`
and the internet, not a running app, and it never prints a key.

| It says | Meaning | What to do |
|---|---|---|
| `ok` | The service took the key | |
| `missing` | The settings named after it are empty | Fill them in, or leave the service off |
| `refused` | The service turned the key down | Make a new key, or correct the name, password or chat id |
| `unreachable` | No proper answer in 10 seconds | Check the address and the port, and whether the service runs. A request limit and an outage look like this too |
| `not checked` | No call that only reads can try it | Watch it after you turn it on |
| `not chosen` | There is nothing to check yet | Live prices wait for a provider |

It ends with an error when a line says `refused` or `unreachable`. A value set in the shell wins over `.env`, as it does
for Docker Compose.

It runs on this computer, not inside Docker. It finds WorldMonitor at `127.0.0.1:3000`, or at `WM_PORT`. Any other
address that only Docker knows, such as `http://mlflow:5000`, shows `unreachable` although the app may reach it.

## The keys

| Service | In `.env` | Where to get it | The check |
|---|---|---|---|
| E-mail about sign-ins | `SMTP_*` and `PUBLIC_URL` | Your mail provider | Signs in to the mail server |
| Alerts by e-mail | `HARNESS_NOTIFY_EMAIL_*` | Your mail provider | Signs in to the mail server |
| Alerts by Telegram | `HARNESS_NOTIFY_TELEGRAM_BOT_TOKEN`, `..._CHAT_ID` | @BotFather. Write to the bot once | Looks the chat up |
| Alerts by webhook | `HARNESS_NOTIFY_WEBHOOK_URL`, `..._SIGNING_KEY` | Your own receiver | None: a call would post a message |
| AI model | `GEMINI_API_KEY` | https://aistudio.google.com/apikey | Lists the models. It does not try `GEMINI_MODEL` |
| World news | `WORLDMONITOR_URL`, `WORLDMONITOR_API_KEY` | `scripts/worldmonitor.sh start` fills them in | Lists its tools |
| Its data | `FINNHUB_API_KEY`, `FRED_API_KEY`, `EIA_API_KEY` | The addresses in `.env.example` | Reads one value from each |
| Its AI model | `LLM_API_URL`, `LLM_API_KEY`, `LLM_MODEL` | Your AI provider | Lists the models, if the address ends in `/chat/completions` |
| US and world figures | `OPENBB_*` | `scripts/openbb.sh` fills them in. It needs `FRED_API_KEY` | Reads one series |
| Training runs | `MLFLOW_TRACKING_*` | Your own MLflow server | Looks for one experiment |
| Daily prices of NSE | None | [Real NSE prices](../real-data.md) | Nothing to check |
| Live prices | None yet | No provider is chosen | `not chosen` |

The app's own passwords are not here. `scripts/setup.sh` makes them, and `scripts/check.sh` checks the running app.

## Turn them on, one at a time

For each step:

1. Fill in its settings and run `scripts/check-keys.sh`. Go on only when its line says `ok`, or `not checked`.
2. Start the app again, so that it reads `.env`: `scripts/start.sh`, or stop and start `scripts/dev.sh`.
3. Watch it for one trading session before the next step.

For WorldMonitor and OpenBB, start their script first: it fills in their address and login. Then run the check.

The messages come first, so that trouble with a later step reaches you.

| Step | Turn it on | Watch |
|---|---|---|
| 1. E-mail about sign-ins | `SMTP_HOST` and the rest of `SMTP_*` | Sign in from a new browser and see the notice arrive. `docker compose logs api` has `account_mail_sent` or `account_mail_failed` |
| 2. Alerts | The settings of one channel, and `HARNESS_NOTIFY_..._ENABLED=true` | With `scripts/start.sh --metrics`, send a test alert: step 7 of [Operations](operations.md). `docker compose logs notifier` |
| 3. AI model | `GEMINI_API_KEY`, and the two `AI_..._USD_PER_MILLION` prices | Ask the chat a question. Admin > AI usage shows calls, failures and cost |
| 4. NSE daily prices | [Real NSE prices](../real-data.md), then `MARKET_PROVIDER=bhavcopy` | The sample badge is gone, and the Data panel has each new session. [DailyPricesLate](daily-prices-late.md) |
| 5. WorldMonitor and its data | The data keys first, then `scripts/worldmonitor.sh start` | `scripts/worldmonitor.sh status`. The headlines carry no sample mark |
| 6. OpenBB, MLflow, if wanted | Their settings, then the switch in Admin > Integrations. OpenBB works with `scripts/dev.sh` only, not in Docker | Their state there is `live` |

After steps 3, 5 and 6, open Admin > Integrations: the service should be `live`, and *Test connection* asks it now.

WorldMonitor keeps its own copy of its keys. After you change one, edit `.worldmonitor/.env` too and run
`scripts/worldmonitor.sh start`.

Real and sample prices never share a paper account: the app keeps one for each price source.

## Go back to sample data

Change `.env` and start the app again. Nothing that was stored is deleted.

| What | Change |
|---|---|
| Prices | `MARKET_PROVIDER=synthetic`. The loaded files and the paper account of the real prices stay |
| World news | Turn WorldMonitor off in Admin > Integrations, then `scripts/worldmonitor.sh stop`. Stored headlines stay |
| OpenBB, MLflow | Turn them off in Admin > Integrations |
| AI model | Empty `GEMINI_API_KEY`. The chat takes simple commands only |
| Alerts | `HARNESS_NOTIFY_..._ENABLED=false` |
| E-mail about sign-ins | Empty `SMTP_HOST`. An admin sees each link and passes it on |

To stop paper trading at once, whatever the data: `scripts/halt.sh "reason"`, see [stop trading](kill-switch.md).
