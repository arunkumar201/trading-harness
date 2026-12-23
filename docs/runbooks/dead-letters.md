# DeadLetters

## What it means

A consumer tried a message five times and gave up. The message is kept in Redis, in the stream that
the alert names, and the work it asked for has **not** been done. For `harness:bus:orders.dead` the
topic is `orders`: the books may miss a step.

## First check

```bash
for topic in orders market alerts jobs; do
  docker compose exec -T api python -m harness_api.bus.dead --topic "$topic"
done
```

Each line has the `consumer` and the `error`.

## Make it safe

For the topic `orders`, stop paper trading: press **Stop trading** in the app, or run

```bash
sed -n 's/^HARNESS_API_TOKEN=\(.*\)/header = "Authorization: Bearer \1"/p' .env |
  curl --silent --config - --header 'Content-Type: application/json' \
    --data '{"engaged":true,"reason":"runbook"}' http://localhost:8000/api/v1/paper/kill-switch
```

The answer has `"trading_state":"HALTED"`.

For the other topics nothing is needed. The messages stay until you send them again. Never delete the
stream: it is the only copy.

## End it

1. Fix what `error` says.
2. Send the messages again. One that was already done is skipped, so this is safe:

   ```bash
   docker compose exec -T api python -m harness_api.bus.dead --topic orders --replay all
   ```

3. Run the first check again. It should count 0, and the alert ends within a minute. A message that
   comes back was not fixed.
4. If you stopped trading, sign in to the app and press **Allow trading again**.
