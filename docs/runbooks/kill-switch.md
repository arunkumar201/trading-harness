# Stop all trading from the command line

```bash
scripts/halt.sh "why you stop"
```

Use it when the web app or the API doesn't work and you want paper trading to stop now. When they do work, the stop button in the app does the same for every account of one organisation.

It needs only the `core` process and PostgreSQL. The web app, the API, Redis and the AI may all be down.

## What it does

1. It asks `core` over a Unix socket. For every paper account of every organisation, `core` cancels the working orders, sets trading to `HALTED` and writes a row in the audit log with who, why and when. Commands that were waiting are refused.
2. If `core` doesn't confirm within 2 seconds, or can't stop every account because one isn't open just then, the script leaves the file `HALT`. `core` looks for it when it starts, before each command, and once a second. While the file exists, trading stays stopped, whatever is in it.
3. An account that is added after the stop, or whose organisation is no longer suspended, opens as `HALTED` too, until a person starts the first organisation's account again.

| Exit code | Meaning | What to do |
|---|---|---|
| 0 | `core` has stopped every account and saved it | Nothing |
| 3 | `core` didn't confirm. The file is there | Check that it worked, as below |
| 1 | Not stopped | See "If the script fails" |

A stop survives a restart. Positions stay as they are: nothing is sold.

## Check that it worked

```bash
docker compose logs --since 10m core | grep trading_halted
```

If `core` is stopped, start it with `docker compose start core`. It halts before it takes any order. While `core` is down, no order can be placed: only `core` writes the account.

`halt_not_saved` in the same log means that PostgreSQL can't be reached. `core` tries again every second.

## If the script fails

Make the file by hand, with one of these:

```bash
docker compose exec -T core touch /run/harness/HALT
docker compose run --rm --no-deps -T core touch /run/harness/HALT   # when core isn't running
```

If Docker doesn't answer either, stop everything that can take an order: `docker compose stop api core`. That doesn't cancel the working orders, so run the script again before you start them.

With `scripts/dev.sh`, the file is `data/run/HALT`, or in the folder that `CORE_RUN_DIR` names.

## Start again

Neither the script nor removing the file starts trading. It takes a person with the admin role:

1. Find out why it was stopped, and check the account in the app.
2. Remove the file, if there is one: `docker compose exec -T core rm -f /run/harness/HALT`. While it is there, `core` refuses a start, and stops trading again within about a second if the API allowed one.
3. Sign in again in the app and allow trading, with a reason. The cancelled orders don't come back.

## Drill

Do this after a change to `core`, on sample data:

1. Place an order that waits, such as a buy after the close.
2. `docker compose stop api redis`
3. `time scripts/halt.sh "drill"` should take less than 2 seconds and exit with 0.
4. `docker compose start redis api`. The order shows as cancelled, and trading as stopped.
