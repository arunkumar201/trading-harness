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
| `sequence` | Rises by one with each event of the same `stream_key`. Only one writer numbers a stream |
| `trace_id` | The same through every step that one request or tick caused |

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

## Change an event

- A new optional field keeps the version. Consumers ignore fields they don't know.
- Any other change (a field removed, renamed, required, or with other allowed values) needs a new class with a `.v2` name. Send both until every consumer reads the new one, then delete the old class and its two files.

The export refuses to write a change that needs a new version, and a test fails when these files and the code differ.
