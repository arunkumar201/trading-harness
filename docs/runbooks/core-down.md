# CoreDown

## What it means

`core`, the one process that may write the paper account, has not answered for a minute. Until issue
#50 is on `main`, `core` does no work and the API places the paper orders itself, so only this alert
notices. After that, orders wait until `core` is back.

## First check

```bash
docker compose ps --all core
docker compose logs --tail 50 core
```

## Make it safe

Never start a second `core` to replace it: two writers can spoil the books.

Stop paper trading: press **Stop trading** in the app, or run

```bash
sed -n 's/^HARNESS_API_TOKEN=\(.*\)/header = "Authorization: Bearer \1"/p' .env |
  curl --silent --config - --header 'Content-Type: application/json' \
    --data '{"engaged":true,"reason":"runbook"}' http://localhost:8000/api/v1/paper/kill-switch
```

The answer has `"trading_state":"HALTED"`.

## End it

```bash
docker compose up --detach core
docker compose exec -T core python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8001/readyz').read())"
```

It should say `"ready":true`. Then look at the orders and the cash in the app. If they are right, sign
in and press **Allow trading again**. A script can't do that, because only a person may.
