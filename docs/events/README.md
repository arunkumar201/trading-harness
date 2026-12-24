# Events

What one process tells another. `schemas/` has the JSON Schema of each event and `examples/` one made-up example of each, for tests. Both are generated: edit `packages/harness/src/harness/events/`, then run from the root:

```bash
uv run --all-packages python -m harness.events.export docs/events
```

## The envelope

Every event has the same outer fields, and its own `payload`.

| Field | Meaning |
|---|---|
| `event_id` | A UUID. Record it, and ignore an event you have already handled |
| `type` | Name and version, such as `order.accepted.v1` |
| `occurred_at` | When it happened, in UTC |
| `producer` | `market`, `core`, `api` or `worker` |
| `stream_key` | What it is about: the account or instrument id. For events about neither, the id of the feed, forecast, alert rule, run or job |
| `organisation_id` | Whose event it is. `default` is the first organisation, and also what an event without it means. A consumer works for that organisation only |
| `sequence` | Rises by one with each event of the same `stream_key`. Only one writer numbers a stream |
| `trace_id` | The same through every step that one request or tick caused. Set it to `trace_id()` from `harness_api.telemetry` |

Rupee amounts and prices are strings, such as `"1500.0000"`. Never read them as a float.

## Send and read

```python
from harness.events import EventEnvelope, parse
from harness.events.catalogue import OrderAccepted

event = EventEnvelope[OrderAccepted](type=OrderAccepted.event_type, payload=payload, ...)
text = event.model_dump_json()

event = parse(text)  # UnknownEventError for a type this process doesn't know
```

In tests, take one from `harness.events.examples.EXAMPLES["order.accepted.v1"]`.

## Between processes

`harness_api.bus` carries events over Redis Streams (6.2 or newer, or Valkey). Topics: `orders`, `market`, `alerts` and `jobs`. Quotes don't go this way, because only the newest one matters.

```python
bus = RedisBus.from_url(url)
await bus.publish("orders", event)


async def book(event, session): ...  # work in this session, and don't commit


await Consumer(bus, engine, topic="orders", name="core", handler=book).run(process.stop)
```

- The work and the note that it is done (`processed_events`) are one database transaction, so a crash or a repeat does the work once. A call to another service inside the handler can still happen twice.
- A handler gets 15 seconds. A message that fails or is left behind is tried again after that, and the ones behind it go on. So events can arrive out of order: compare `sequence` where that matters.
- After 5 tries a message moves to the dead letters, and `bus_dead_letters_total` rises. Time without a database doesn't count as a try.
- An event of an unknown type is skipped.
- The handler runs in the sender's trace: its logs carry the event's `trace_id`, and so does what it publishes with `trace_id()`. See [tracing.md](../tracing.md).
- A message stays in Redis until every consumer has finished it. After you remove or rename a consumer, delete its old one, or the topic grows until Redis is full: `XGROUP DESTROY harness:bus:orders <name>`.
- In tests, use `MemoryBus()`.

List the dead letters, and send them again once the cause is fixed. Consumers that already handled one skip it:

```bash
docker compose exec api python -m harness_api.bus.dead --topic orders
docker compose exec api python -m harness_api.bus.dead --topic orders --replay all  # or ids
```

### Account events

`core` and the API save an account's events in the table `outbox`, in the transaction that saves the account. `harness_api.notify` turns each into notifications and webhook messages. `OutboxRelay` publishes them on `orders`, in order and at least once each. A crash between publishing and marking sends an event again with the same `event_id`. One relay works at a time, whichever process it runs in.

## Change an event

- A new optional field keeps the version. Consumers ignore fields they don't know.
- Any other change (a field removed, renamed, required, or with other allowed values) needs a new class with a `.v2` name. Send both until every consumer reads the new one, then delete the old class and its two files.

The export refuses to write a change that needs a new version, and a test fails when these files and the code differ.
