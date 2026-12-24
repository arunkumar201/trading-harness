# Follow one request through the logs

Each request, tick or research run has one trace id. It is in every log line, event and audit row that it causes, in any process.

1. Get the id: every reply of the API has it in the `X-Request-ID` header, and every log line as `trace_id`. To choose your own, send that header with 8 to 64 letters, digits, `.`, `_` or `-`.
2. Print its lines, oldest first:

```bash
scripts/trace.sh 4bf92f3577b34da6a3ce929d0e0e4736                # the app in Docker
scripts/dev.sh 2>&1 | tee data/dev.log                           # without Docker, keep the output
scripts/trace.sh 4bf92f3577b34da6a3ce929d0e0e4736 data/dev.log
```

The order of a chat message has the trace id of that message, although Confirm is another request with an id of its own. So the id of the message gives its draft, the confirm and the line that `core` logs for the command. If you only have the id of the confirm, its `draft_confirm` line has the other one, as `continues`.

`core` logs one line for each command it runs, `command_done` or `command_refused`, except for its own refresh every few seconds.

A log line is one JSON object: `ts`, `level`, `event`, `process`, `trace_id`, then the details. Values of keys such as `authorization`, `cookie`, `api_key`, `password` and `token` show as `***`, and so do the secrets from `.env`.

## See where the time went

`scripts/start.sh --metrics` also starts Jaeger on http://localhost:16686. Paste the trace id into its search box. If you chose an id that isn't 32 hex digits, search for the tag `trace_id=<your id>` instead. Jaeger keeps traces in memory, so a restart empties it. A plain `docker compose up` turns traces off again.

With `scripts/dev.sh`, start Jaeger yourself and set `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318` in `.env`:

```bash
docker run --rm -p 127.0.0.1:16686:16686 -p 127.0.0.1:4318:4318 jaegertracing/jaeger:2.23.0
```

## In code

```python
from harness_api.telemetry import trace_id, traced

with traced("tick"):  # starts a trace
    event = EventEnvelope[BarClosed](trace_id=trace_id(), ...)
```

Requests, bus consumers and research runs are inside `traced` already, so there only `trace_id()` is needed when you publish an event. A new kind of work that starts by itself, or that another process asked for, needs its own `traced`. Give it the id it was sent, if there is one.
