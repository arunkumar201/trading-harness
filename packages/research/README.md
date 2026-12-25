# harness-research

Research on one NSE stock: seven researchers (price, market, company, news, risk, strategy, forecast)
work side by side, a reviewer argues against their claims, and every claim in the report links to a stored source. A
report shows what speaks for the stock and against it, and ends with points to weigh. It never says
to buy or sell.

## Join it to the app

```python
research = build_research(
    engine,
    runner.run,
    chat_model=model,
    model_name=name,
    live_news=settings.worldmonitor_url is not None,
)
registry.register(research.connector)  # before the chat agent is built
await research.service.work(stop_event)  # in the worker process
```

The app's migration creates the `research_runs` table from `harness_research.metadata`.
The engine's PostgreSQL database must be UTF-8.

## Tools it adds

`start_research`, `get_research_report`, `list_research_runs`, `cancel_research`,
`get_stock_news`, `get_event_impacts`. None touches the paper account. Starting and cancelling are `act` tools: chat
allows them only when the person's own message asks.

## The agents

Each has one file in `agents/`: its tools, what it gathers, how many claims it may make and how
long it may take. Its words are in `agents/prompts/`, one text file for each version. To change a
prompt, copy it to the next version and point its agent there: a stored report lists the versions
it used, and a test fails when an old file changes. Researchers answer in one shape (`Work` in
`agents/base.py`), and the reviewer in its own (`Verdicts` in `agents/reviewer.py`).

- **risk** makes the case against the stock from its falls. If no claim against the stock is left,
  the app adds the falls it worked out itself, and says so.
- **company** knows the name, the sector and how the stock did beside up to 4 peers. The app has no
  source for results, debt or shareholding, and each report says that.
- **strategy** runs one quick backtest over about a year: a momentum rule on the stock and up to 4 peers of
  its sector, or buying and keeping the stock when it has none. The result, its costs and every limit that
  the backtest names go into the report. It takes no side: a rule's result says nothing of the stock. In the app
  this backtest counts against the plan's backtests, as one from the chat does. A plan with none left costs
  this part of the report only. Prices that are not adjusted for splits are not tested.
- **forecast** reads the app's saved forecasts with their costs and track record. A model that is not in use,
  or has too few finished forecasts, is called not proven in the text and in a warning, and code marks every claim
  about it, and about a forecast that was made late, as a neutral opinion with low confidence. The report tells which
  way a model leans and not the chance it gives, because a report holds no odds.
- **reviewer** sees the claims and their sources. It doesn't see who made a claim, how sure they
  were or what they said is unknown.

## What keeps it honest and safe

- Researchers gather their data in code, from seven tools that draft no order and
  touch no account. The model picks no tool and sends nothing, so web text it reads can't make it act.
- Headlines that read like instructions never reach the model. A claim or a reviewer's note that
  reads like one is left out of the report, which the chat model reads. The check is by English
  patterns only, so `evals/` shows that a text which gets through changes nothing. A plain report
  that a body may override its own rule is kept.
- Each stored source keeps `available_at` (when this app first had it, also after a restart), a
  SHA-256 of its text and a `quote` of at most 200 characters in its own words. If the stored text
  no longer fits its hash, reading the report warns about it. That catches a slip, not someone who
  can write to the database and changes the hash too.
- A claim with no real source is removed. So is one with a figure or date its source doesn't
  hold, with the same unit and direction. Words such as "doubled" are the reviewer's job.
- A claim that rests only on headlines is always an opinion with low confidence.
- Confidence is a word: high, medium or low. Each step can only lower it.
- A claim that gives advice, a price target, odds or a size is left out, by English patterns.
  Fields a model adds, such as a target price, are never read.
- A researcher that fails, or takes over a minute, costs its own part of the report. The report
  names what is missing.
- The reviewer can lower or drop a claim, never add one. If it fails, every claim is an opinion.
- Each run has limits on tokens, cost, steps and time (`Limits`). The default prices per token
  are assumed ceilings: set the real ones for your model.
- A cancelled run starts no new call after 2 seconds, and a call under way is cut off in that
  time. The worker looks for a cancel every half second (`heartbeat_seconds`).
- The checkpoint is saved after every step, so a run picked up after a crash repeats nothing
  that finished.

## Without keys

No model key: reports list facts and headlines, marked as not analysed. No WorldMonitor: the news
is made-up sample news and the report says so. The same goes for company announcements until
`oq sync-announcements` has saved some. Beside real prices nothing is made up: there is then no news and
no announcement, and the report says that they are not loaded.

## From an event to stocks

`harness_research.mapping.map_events(events, instruments)` says which of the stocks each event
bears on, which way, how strongly, under which rule and on what evidence. An event is anything
with `id`, `title` and `country`. It uses no model. `explain_events` groups the answer by headline and
reason for the `get_event_impacts` tool, `GET /api/v1/intelligence/impacts` and `/impacts`. The news
researcher adds the links of its stock to the headline they come from, so a report cites both. The app also
stores the links with each news event, for the headlines and the chart.

- The links are rules, not forecasts, and every place that shows them says so.
- Events are read only where a reason could be stated: fighting in West Asia, fighting between India
  and Pakistan, sanctions on Russian oil, US tariffs on India as a whole, India's duty on steel
  imports, and national elections, which never get a direction. Other wars, state elections and
  tariffs on one kind of goods link to nothing.
- A factor (those, and crude oil, rupee, US rates, monsoon, steel, gold) links to stocks through
  `data/exposures.yaml`. A row with no `https` source is refused. `strength` is a judgement.
- Direction is read only from words next to the factor. A question, a denial or two opposite
  moves give 0, and a fall is read as the mirror of a rise, with the row's `reason_down`.
- A title that only names a company links to it with direction 0.
- The 40 examples in `tests/test_mapping.py` were written with the rules, so they show what the
  rules cover, not how often they are right on new headlines.

## India first

News is ordered company, then sector, then market, with Indian items first. Bank, auto, FMCG and
infrastructure news from abroad isn't matched to Indian stocks. `india.py` holds names for large
NSE companies, for price files that carry only symbols.

## Test

```bash
uv run --all-packages pytest packages/research/tests packages/research/evals
TEST_DATABASE_URL=postgresql+asyncpg://... uv run --all-packages pytest packages/research/tests
```

`evals/ten_stocks.json` holds ten sample stocks, each with recorded answers and one planted false
claim. The recorded reviewer knows which one it is, so this tests what the app does with a verdict.
It doesn't show how well a real model reviews.
