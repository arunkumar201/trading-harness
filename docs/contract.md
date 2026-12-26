# Contract between the parts

Three parts are built side by side. This page is what they agree on. Change it first, then the code.

## `packages/harness` (Python library, no web, no database)

```python
# harness/tools/       Connector, Tool, ToolInput, ToolResult, ToolRegistry, Effect, Health, and the errors:
#   ToolError > ToolInputError, ToolTimeout, ToolUnavailable, ToolForbidden
#   The registry checks the arguments, stops a tool at Tool.timeout_s, and refuses an `admin` tool to everyone
#   ToolResult.untrusted_text repeats the strings in `data` that strangers wrote, such as headlines. The chat
#   sends each to the model as {"outside_text": "..."}. The field is never in an API answer or a saved chat
# harness/tools/testing.py   assert_tool_contract(tool, arguments): the checks every tool must pass

# harness/market.py
class Bar(BaseModel): date, open, high, low, close, volume
class Instrument(BaseModel): symbol, name, sector, exchange="NSE", isin: str | None
class DataMeta(BaseModel): source: str; as_of: date | None; adjusted: bool; synthetic: bool; issues: list[str]
class MarketDataProvider(Protocol):
    name: str
    synthetic: bool
    def instruments(self) -> list[Instrument]
    def bars(self, symbol: str, start: date | None = None, end: date | None = None) -> tuple[list[Bar], DataMeta]
    def panel(self, symbols: list[str], start=None, end=None) -> dict[str, pd.DataFrame]   # open/high/low/close/volume, wide
    def raw_closes(self, symbols: list[str], start=None, end=None) -> pd.DataFrame   # as traded; paper trading prices at these
    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]   # splits and bonuses
    def last_session(self) -> date
class ShareAction(BaseModel): symbol, ex_date, ratio   # one share held before is `ratio` shares
class SyntheticProvider    # seeded, repeatable, labelled synthetic
class BhavcopyProvider     # reads the old oq_data store. The app reads harness_market.StoredHistory (harness_api/prices.py)
class UnknownSymbol(ToolError)

# harness/calendar.py    SessionCalendar: NSE's trading days with special sessions; raises CalendarGap for a year with no holiday list
# harness/quality.py     check_bars(...) -> list[QualityIssue]   (missing session, bad OHLC, zero volume, stale, jump)
# harness/regime.py      market_regime(provider, as_of=None) -> MarketRegime
# harness/screener.py    screener(provider, limit=..., offset=0) -> ScreenerData, screen(rows, ScreenFilters) -> (rows, ScreenSort)
# harness/research.py    BacktestSpec, BacktestReport, run_backtest(provider, spec), factor_ic(...)
# harness/paper.py       PaperAccount, RiskLimits, AccountSnapshot, OrderTicket, OrderView, to_state()/from_state()
# harness/sample/        SampleMarket (the ports, on SyntheticProvider prices), recorded_day(), read_trades(), ReplayQuotes
# harness/connectors.py  MarketConnector(provider), ResearchConnector(provider, on_run=None), PaperConnector(account)
```

Tool names: `list_instruments`, `get_price_history`, `get_market_overview`, `get_market_regime`, `run_backtest`,
`replay_backtest`, `start_backtest`, `get_backtest`, `get_factor_ic`, `get_paper_account`, `draft_paper_order`, `cancel_paper_order`. WorldMonitor's
connector lives in the API and adds `get_world_events`, `get_world_market_data`. The API also adds `get_service_status`
`get_stock_forecast`, which reads the saved forecasts (with real prices only those of a model in use; the others stand in `held_back`
without figures), `get_forecast_rankings`, which ranks them, and `get_paper_performance`, which reads the saved history.
`packages/market` adds `get_company_announcements {symbol, limit, as_of}`: its data is `AnnouncementList` below.
The API adds `get_stock_timeline {symbol, limit}`, which only reads, so a viewer and an MCP key may use it: its data is `StockTimeline` below.

## `apps/api` (FastAPI, port 8000)

All JSON is snake_case. The web app's types come from this API: after a change to its shapes, run
`scripts/generate-api-types.sh` and commit `apps/web/src/api/schema.gen.ts`. CI fails while that file is old.

Money and prices of the paper account are decimal text, such as `"100000000.01"`, because a JSON number
can't hold every amount: all rupee fields of `AccountSnapshot`, `OrderView`, `OrderTicket`, `RiskLimits` (also
`tick_size`), `LimitUse` and drafts. A ticket's `price` and `trigger_price` are also accepted as numbers. Share counts
are whole numbers. Market prices and backtest results are numbers, since nothing is booked from them; the trades of a
backtest are decimal text too.

Errors: `{"error": {"code": "...", "message": "plain sentence"}}`.
`X-Request-ID` is the trace id. The OpenAPI document is at `/api/openapi.json`, behind login.

| Method and path | Returns |
|---|---|
| `GET /healthz` | `{"status":"ok"}`, process is up |
| `GET /readyz` | `{"status":"ok"\|"degraded","checks":{"database":"ok"\|"down","redis":"ok"\|"down"\|"not_configured","books":Books,"accounts":Books},"detail":str\|null}`. `accounts` is the worst of the books of every other organisation, looked at every 10 seconds at most. No login, so `detail` is a fixed sentence about the books that names nobody. The reason of a stop is in `/services` |
| `GET /metrics` | Prometheus text: `http_requests_total`, `http_request_duration_seconds`, `worldmonitor_unknown_categories_total` the `monitoring_*` numbers of the alerts, and those of the process, such as its memory. No login; nginx hides it |
| `GET /api/v1/services` | `{"services":[ConnectorStatus and "setup":str\|null], "chat":{"mode":"gemini"\|"commands","model":str\|null}, "live_trading": false, "trading":{"state","reason","books":Books,"differences":[str]}}`. `setup` names the settings and commands that switch a service on, for an admin only; `detail` never does |
| `GET /api/v1/status` | `StatusView` below: each part of the app and the age of its data, in words for a customer. It names no setting |
| `GET /api/v1/guide` | `GuideView` below: the caller's first steps |
| `GET /api/v1/company-settings` | `CompanySettings` below: where the caller's organisation is and what it trades. Any role may |
| `POST /api/v1/company-settings` body `{"country","home_market","currency","time_zone"}` | `CompanySettings`. An admin with a recent login. 422 for what isn't open, which is all but India and NSE for now, also where there are made-up US shares; 409 for another currency once the organisation has traded. The activity log keeps the old and the new values |
| `GET /api/v1/company-settings/paper-accounts` | `{"own_accounts":bool,"max_at_stake":str,"max_day_loss":str}`: see [Whose paper account](#whose-paper-account). Any role may |
| `POST /api/v1/company-settings/paper-accounts` with the same body | the same, saved. An admin with a recent login. It changes nobody's account |
| `GET /api/v1/company-settings/us-shares` | `{"on":bool,"available":bool,"why_not":str\|null}`: see [Practise with US shares](#practise-with-us-shares). Any role may |
| `POST /api/v1/company-settings/us-shares` body `{"on":bool}` | the same, saved. An admin with a recent login. 409 `conflict` with the reason when it is not `available`. In the activity log as `organisation.us_shares` |
| `POST /api/v1/guide` body `{"hidden":bool}` | `GuideView`. Closes the guide on every computer of this person, or brings it back. Any role may |
| `GET /api/v1/preferences/workspace` | `{"workspace":Workspace\|null,"version":0}`: how the caller arranged the app, with their other watchlists and saved screens. Null until one was saved |
| `POST /api/v1/preferences/workspace` body `{"workspace":Workspace,"version":int}` | the saved one with its new `version`, by the same rule as the watchlist: 409 when `version` isn't the newest. Any role may |
| `POST /api/v1/admin/export` body `{}` | a ZIP file: what everyone in the caller's organisation shares, and its activity log. An admin with a recent login; see data and closing an account |
| `GET /api/v1/tools` | `{"tools":[{"name","description","effect","connector","input_schema"}]}` |
| `POST /api/v1/tools/{name}` body `{"arguments":{}}` | `ToolResult`. A viewer may run the tools whose `effect` is `read`, but not `run_backtest` |
| `GET /api/v1/market/instruments` | `{"instruments":[Instrument],"meta":DataMeta}`. A BSE listing has the symbol `BSE:INFY` and comes after the NSE ones, and a US share, such as `NYSE:HARBYLUX`, comes last and only where [US shares](#practise-with-us-shares) are on. That symbol works for bars, live prices, orders, alerts and the watchlist. Both listings of a company count as one stock for the largest position and for a stock that is switched off. Rankings, the screener, backtests of every stock and forecasts have each company once, by its NSE prices. Sample prices have both exchanges, `bhavcopy` only NSE |
| `GET /api/v1/market/markets` | `{"markets":[MarketNow]}`: the markets that the caller's organisation has, the Indian ones first, and which are open now; see [Practise with US shares](#practise-with-us-shares) |
| `GET /api/v1/market/search?q=&exchange=NSE\|BSE\|NYSE\|NASDAQ&limit=10` | `ListingSearch` below: every listed share by name, ticker, scrip code, ISIN, old ticker or common name, the best match first. `limit` is at most 50. An empty `q` gives no results; see [The list of shares](#the-list-of-shares) |
| `GET /api/v1/market/listings?symbols=INFY,BSE:INFY` | `ListingLookup` below: exactly these symbols, 100 at most, in the order asked. Unknown ones are left out |
| `GET /api/v1/market/overview` | `OverviewData` below |
| `GET /api/v1/market/bars/{symbol}?days=180&interval=1d` | `{"symbol","interval","bars":[Bar],"currency":"INR","meta":DataMeta}`. `interval` `1m`, `5m`, `15m` or `1h` gives today's bars from the live feed; see live prices below. A US share has `1d` only |
| `GET /api/v1/market/quotes?symbols=A,B` | `QuoteBatch`: the newest live prices; see below |
| `GET /api/v1/market/stream?symbols=A,B` | server-sent events `quotes` and `bar.corrected`: all asked for first, then what changed; see live prices below |
| `GET /api/v1/market/regime?as_of=2026-06-30` | `MarketRegime` below. No `as_of` means the newest session; before 1990 is 422 |
| `GET /api/v1/market/screener?limit=500&offset=0` | `ScreenerData` below, one row a stock in the order of `/market/instruments`. `limit` is at most 5000 |
| `GET /api/v1/market/announcements?symbols=TCS,INFY&limit=50` | `AnnouncementFeed` below: several companies in one list, newest first. Without `symbols`, every company. `limit` is at most 200 |
| `GET /api/v1/market/announcements/{symbol}?limit=10&as_of=2026-12-21` | `AnnouncementList` below, newest first. `limit` is at most 50. `as_of` is optional: only what was public by the end of that day in India |
| `GET /api/v1/market/timeline/{symbol}?limit=30` | `StockTimeline` below, newest first: announcements, linked news and large price moves of one stock. `limit` is at most 100. Unknown symbol 404 |
| `GET /api/v1/data/status` | `{"sources":[DailySourceStatus]}`, one for each source that is collected or was, and `announcements` when `ANNOUNCEMENTS_SYNC` is on or was |
| `GET /api/v1/data/backfills` | `{"backfills":[Backfill]}`: past days being loaded, the newest 20 requests first |
| `POST /api/v1/data/backfills` body `{"source":"sample\|nse\|bse","start":"2026-01-01","end":"2026-12-18"}` | `Backfill`, for an operator. Complete days are left alone, so asking again is safe, and one day as both dates retries it. 409 `integration_off` while the source is off, 422 for days without a holiday list or file |
| `POST /api/v1/data/backfills/{id}/cancel` | `Backfill`, for an operator. A running one stops within seconds and keeps the days it has |
| `GET /api/v1/intelligence/events?symbols=TCS,INFY&sector=IT&category=economic&severity=high&country=IN&limit=30` | `{"events":[Event],"meta":{"source","as_of","health","detail","synthetic"}}`, newest first from the stored events. Every filter may be left out, and an event must fit all that are given. `limit` is at most 100. With WorldMonitor off or down it is still 200 with what is stored, and `health` is `"not_configured"` or `"down"`. Off with nothing stored -> made-up headlines with `synthetic:true`, never stored, and none beside real prices (`MARKET_PROVIDER=bhavcopy`): then the list is empty and `detail` says so |
| `GET /api/v1/intelligence/impacts?symbol=&limit=10` | `{"events":[LinkedEvent],"note","meta":{"source","as_of","synthetic","stocks_synthetic","detail"}}`, newest first: which stocks the headlines could touch and why. WorldMonitor off -> made-up sample headlines with `synthetic:true`, or beside real prices no events and a `detail` that says the news is not loaded; set up but down -> 400 `tool_error`, never sample news; unknown symbol 404 |
| `GET /api/v1/macro/series` | `{"series":[MacroSeries],"meta":{"source","notice","terms_url","synthetic":bool}}`: the macro series that an operator chose. Show the notice and the link with them. `meta.synthetic` says that all of them are made up, see [Integrations](#integrations). 409 `integration_off` while OpenBB is off |
| `GET /api/v1/macro/series/{id}?days=365` | `{"series":MacroSeries,"points":[{"date","value"}],"corrected":0,"links":[{"symbol"\|"sector","when_up":"up\|down\|unclear","strength","reason","source_url"}],"meta"}`. `links` are hand-written rules about a rise of the series, not forecasts. `days` is 30 to 3650 |
| `GET /api/v1/forecasts/stocks/{symbol}?horizon=5` | `StockForecasts`: the newest answer for each horizon, or for one. Nothing saved -> 200 with empty lists |
| `GET /api/v1/forecasts/stocks/{symbol}/history?horizon=5&limit=60` | `ForecastHistory`, newest first, each with what followed. `limit` is at most 250 |
| `GET /api/v1/forecasts/rankings?horizon=5&allow_experimental=false` | `ForecastRankings` of the newest session. Without `allow_experimental` only an `active` model is ranked |
| `POST /api/v1/research/backtests` body `BacktestSpec`, and `"strategy_version":int\|null,"force":bool` | 202 `BacktestRun`, `queued`; 200 when the same run is done already; 400 when it can't work, 429 when too many wait |
| `GET /api/v1/research/backtests` / `/{id}` | `{"runs":[BacktestRunSummary],"jobs":[BacktestJob]}` / `BacktestRun`. Only your own. `engine` of a summary is `paper` (with the risk limits of the paper account) or `quick` (an estimate without them) |
| `POST /api/v1/research/backtests/{id}/cancel` | `BacktestRun`; 409 if it is done or has failed |
| `GET /api/v1/research/options` | `{"model":str\|null,"depths":[{"depth":"standard"\|"committee","open":bool,"reason":str\|null,"max_cost_usd","rounds","runs_per_day"}]}`: what research may be started now, and the most it can cost |
| `GET /api/v1/research/runs/{run_id}/events?after=0` | Server-sent events. `run` at the start and at each change: `{"run_id","symbol","question","depth","status","error","created_at","updated_at","steps":[names in order]}`. `step`: `{"id","step","state":"working"\|"done"\|"failed","detail","at"}`, every one behind the id `after`. The stream closes once the run has ended. Only your own runs; another's is 404 |
| `GET /api/v1/factors` | `{"factors":[{"id","name","themes","formula"}],"sectors":[str],"horizons":[int],"max_stocks":int}`. Like the four below, 409 `integration_off` while `vibe_factors` is off |
| `POST /api/v1/factor-runs` body `{"factor":"roc20","horizon":5,"sector":str\|null,"years":3}` | 202 `FactorRun`, `queued`, for a trader. 400 when it can't work, 429 at the person's limit |
| `GET /api/v1/factor-runs` / `/{run_id}` | `{"runs":[FactorRun],"tried":int}`, newest first and without results / `FactorRun` with its `result`. `tried` is how many different factors this person has tested. Only your own |
| `POST /api/v1/factor-runs/{run_id}/cancel` | `FactorRun`; 409 when it has ended |
| `GET /api/v1/admin/ai-usage?days=30` | For an admin, about their own organisation: `{"model","input_usd_per_million","output_usd_per_million","days","features":[{"feature","integration","title","state","month_usd","monthly_cap_usd","daily_cap_usd_per_person"}],"rows":[{"day","owner","name","feature","calls","failed","input_tokens","output_tokens","cost_usd"}],"budget_used_usd","budget_usd":number|null}`. The budget is `ai_cost` of `GET /billing`. Days are in UTC, and `days` is at most 90 |
| `GET /api/v1/paper/account` | `AccountSnapshot` |
| `GET /api/v1/paper/risk` | `RiskView`: every limit and how much of it is used |
| `GET /api/v1/paper/performance` | `PaperPerformance`: the daily equity curve, return, risk and a benchmark |
| `GET /api/v1/audit?before=120&limit=100&person=&since=&until=&kind=orders` | `{"entries":[AuditEntry],"next":int\|null}`, newest first. `next` is the `before` of the following page; `limit` is at most 200. `person` is the start of a name and finds what they did and what is about them; `owner` finds the nameless login. `since` and `until` are days in India (`2026-12-22`), both included. `kind` is `orders`, `safety` (stops and limits), `people` (sign-ins and users) or `system` (the app itself) |
| `GET /api/v1/paper/orders?limit=50&cursor=` | `{"orders":[OrderView],"next_cursor":str\|null}`, newest first. Send `next_cursor` as `cursor` for older ones; null means there are none. `limit` is at most 200 |
| `POST /api/v1/paper/orders` body `OrderTicket` with a `client_order_id` | `OrderView`. The same id again returns the first order, and with a different order it gives 409 `conflict`. A refused order is 200 with `status:"REJECTED"`, `reason_code` and `reason` |
| `PATCH /api/v1/paper/orders/{id}` body `{"quantity"?:int,"price"?:str,"trigger_price"?:str}` | `OrderView`: the same order, changed in one step. See [Change a waiting order](#change-a-waiting-order) |
| `DELETE /api/v1/paper/orders/{id}` | `OrderView` |
| `POST /api/v1/paper/kill-switch` body `{"engaged":bool,"reason":str}` | `AccountSnapshot`. For every account of the organisation |
| `POST /api/v1/paper/trading-state` body `{"state":"ACTIVE"\|"REDUCING"\|"HALTED","reason":str}` | `AccountSnapshot`; 409 while the books or a loss limit of your account block it. For every account of the organisation |
| `POST /api/v1/paper/limits` body `{"limits":RiskLimits,"reason":str}` | `AccountSnapshot`. Send every limit, with the `version` you edited; 409 when that isn't the newest. For every account of the organisation |
| `POST /api/v1/paper/reset` body `{"starting_cash":str,"starting_dollars"?:str,"reason":str}` | `AccountSnapshot`: the practice account started again. For an admin with a recent login; see [Reset the practice account](#reset-the-practice-account) |
| `GET /api/v1/paper/drafts` | `{"drafts":[Draft],"synthetic":bool}`: the caller's own that still wait; see drafts below |
| `POST /api/v1/paper/drafts/{id}/confirm` `{"draft_hash"}` | `OrderView`; see drafts below |
| `DELETE /api/v1/paper/drafts/{id}` | 204; 409 if already confirmed |
| `GET /api/v1/analysis/scan?signal&trend&pattern&sector&text&sort&descending&offset&limit` | `Scan`: `{"rows":[ScanRow],"total","read","stocks","loading","sectors","session","price_time","live","synthetic","source","score_version","score_tested"}`. Filtered, sorted (`score`, `change_pct`, `rsi`, `volume_ratio`, `symbol`) and paged (`limit` up to 200) on the server. `total` counts what fits. Its shape is in `harness_analysis/scan.py`. 409 `integration_off` while Live analysis is off |
| `GET /api/v1/analysis/stream?symbols=A,B` | server-sent events `update` `{"analyses":[Analysis],"events":[Event]}`: all asked for first, then what changed. No `symbols` means every watched stock. Unknown symbol 404. 409 `integration_off` while Live analysis is off, and an open stream then ends |
| `GET /api/v1/preferences/layouts` | `{"layouts":[Layout]}`, by name: the caller's own |
| `POST /api/v1/preferences/layouts` body `Layout` | `Layout`. Replaces the one of the same name, whatever its capitals; 409 with 30 already |
| `DELETE /api/v1/preferences/layouts?name=` | 204; 404 unknown |
| `GET /api/v1/preferences/watchlist` | `{"symbols":["RELIANCE"]\|null,"version":0}`: the caller's own, in their order. Null until one was saved |
| `POST /api/v1/preferences/watchlist` body `{"symbols":[..500 at most],"version":int}` | the saved list with its new `version`. Send the `version` you changed, 0 for the first; 409 when it isn't the newest: read it again and put your change on top. Any role may |
| `POST /api/v1/chat` body `{"conversation_id":str\|null,"message":str,"retry":false,"replaces":null,"attachment_ids":[]}` | server-sent events, below. `retry` answers the last question of the chat again, in place of its first answer. It does nothing when the message is another one. `replaces` is the text of the last question, to edit it: the new one and its answer take their place; 409 when that answer made a draft or a suggestion, or ran an order tool |
| `POST /api/v1/chat/attachments?name=chart.png`, the file itself as the body | `{"id","name","media_type","size"}`. PNG, JPEG, WebP or PDF up to 5 MB; TXT, CSV or MD up to 200 KB; 100 MB for each person. 422 another kind or content that doesn't fit its name, 413 too large. Send the ids as `attachment_ids`: 5 files and 10 MB a message. A file that no message took is removed after 24 hours |
| `GET /api/v1/chat/attachments/{id}` | the file. Only your own, 404 otherwise. A file goes with its chat; a retry or an edit keeps it. Without an AI model files are saved and not read, and the answer says so. With one they go to the model provider, as data and never as instructions |
| `DELETE /api/v1/chat/attachments/{id}` | 204. Only your own, 404 otherwise |
| `GET /api/v1/chat/conversations` / `/{id}` | list / `{"id","title","messages":[ChatMessage]}`. Only your own. The list has the newest 100; `?search=` looks in the titles and in what was written |
| `PATCH /api/v1/chat/conversations/{id}` body `{"title":str}` | the conversation, as in the list |
| `DELETE /api/v1/chat/conversations/{id}` | 204. Its messages go with it; orders, alerts and runs that came from it stay |

```jsonc
// Event
{"id":"...","title":"...","category":"news|conflict|economic|disaster|cyber|other","severity":"low|medium|high|unknown",
 "country":"IN"|null,"source":"...","url":null|"https://...","occurred_at":"ISO"|null,
 "available_at":"ISO","linked_stocks":3,"impacts":[EventImpact]}
// title, source, url and reason are outside text: show them as text, and open only http(s) links.
// An event is stored once and stays as it was then. available_at is when this app first had it.
// EventImpact {"symbol":"TCS","direction":"up|down|unclear","strength":"low|medium|high","reason":"Crude oil up: ...",
//   "rule_id","source_url":null|"https://..."}. It explains; it is not a forecast. impacts has at most 8, the strongest first, and
//   linked_stocks counts the stocks in all. With symbols or a sector, both have only the stocks that fit.
// "other" is a WorldMonitor category this app doesn't know. The API counts and logs each such story once.

// StatusView {"overall":"ok|limited|problems|down","checked_at","parts":[{"key","title","state":"ok|limited|down|off","detail"}],
//   "data":[{"key":"daily|live|forecasts|news","title","state":"ok|late|sample|none","as_of":"date"|null,"at":"ISO"|null,"detail"}]}
//   "off" is what nobody switched on, and is no fault. "down" overall means that nothing can be saved. "limited" background work
//   means that a job has waited longer than 10 minutes. The part `account_check` is the daily check of the paper account
//   against its trades and prices: "down" when the newest check found a difference, "off" when no worker has made a check
//   yet. With the database down, "data" has no forecasts and news.
//   "live" is "late" while the newest real price is stale: the feed is not sending.
// GuideView {"hidden":bool,"workspace":[{"key","done"}],"you":[{"key","done"}]}. "workspace" is empty unless the caller is an admin,
//   and "you" has only what the caller's role may do. "done" comes from what is stored, never from a tick.
// CompanySettings {"country":"IN","home_market":"NSE","currency":"INR","time_zone":"Asia/Kolkata","currency_locked":str|null,
//   "markets":[{"code","name","country","currency","time_zone"}]}. "currency_locked" says why the currency can't change, and
//   "markets" are the open ones, from which all four values have to come. These are the values of an organisation that never chose.

// QuoteBatch
{"quotes":[{"symbol":"ZELQORA","last":101.5,"open":100.0,"high":102.0,"low":99.5,"prev_close":100.5,"volume":1200,
 "time":"ISO, UTC","quality":"ok|stale|suspect|simulated"}],"meta":DataMeta}
// Live prices. With no live feed all three answers are 404 `not_found`: use daily prices. `symbols` takes `INFY`,
// `NSE:INFY` or `BSE:INFY`. A stock that is unknown, has no live price yet or has no known previous close is left out,
// so `quotes` can be empty. `open`, `high`, `low` and `volume` count from when the feed started.
// Sample prices have a live feed by themselves. With `MARKET_PROVIDER=bhavcopy` there is one only when a source of real
// live prices has its key in `.env` and `REDIS_URL` is set: `market` streams it, `meta.synthetic` is false and a good
// price is `ok`. No such source exists yet. One whose prices don't fit `MARKET_PROVIDER` is not streamed, and its
// integration is `degraded`, so sample and real prices are never mixed.
// Whether there is a live feed is decided by the key when the API starts, not by the integration's switch. Started with the
// switch off, the three answers are 200 with no prices. Switched off later, they keep the last prices, marked `stale`.
// Either way, price alerts wait for new ones.
// When `market` loses its connection to a source, every price of a market that isn't shut is `stale` at once, and stays
// so until a newer price of that stock comes in. The source is asked again by itself, after 1 second and then up to 30.
// The stream. Each event's data has `seq`: 1 for the first of a connection, then one more each time, over both kinds of
// event. A jump means that one was lost: close and connect again, which starts with every price.
//   event: quotes         data: {"seq":1, ...QuoteBatch}   the first has every price asked for, later ones what changed
//   event: bar.corrected  data: {"seq":2,"symbol":"INFY","interval":"1m","bar":{"time","open","high","low","close","volume"}}
// `bar.corrected` is a one-minute candle that had closed and has changed: replace the one with the same `time`, or add it.
// For a larger interval, ask for its bars again. A candle that only closes is not sent. Where prices come over Redis, a
// trade older than the stock's newest price never arrives, so it corrects nothing.
// A slow reader skips to the newest price. A price that grows old is sent again with `quality:"stale"`. When there is
// nothing to send, a comment line `: still working`, without a `seq`, comes every 2 seconds. A client that takes nothing
// for 5 seconds loses its stream, the answer unfinished, and others don't wait for it. Its connection closes only once
// what was already sent has been read, or when a proxy gives up on it. The server notices a slow client when its send
// buffers are full, so on a quiet stream that can take much longer.
// A stream takes at most 500 symbols (422). One login session, or one caller without a login, has at most 20 streams
// open (429 `too_many_requests`). The web app opens several for a longer list, and each counts its own `seq`.
// Intraday bars are {"time":"ISO, UTC","open","high","low","close","volume"}, counted from 09:15 IST, the last one still
// open. They cover the newest day the feed saw and `days` is ignored. They start with the feed, or with the API where
// prices come over Redis, and there a high or low that lasted under 0.005 seconds can be missing. `meta.issues` says when
// the first bar is after the open and when trades may be missing.
// LinkedEvent  the headline as in Event ("title" and "source" are untrusted text) and its links:
{"id","title","source","url":null,"country":null,"occurred_at":null,"links":[{"basis":"rule","rule_ids":["crude-ioc"],
 "what":"crude oil up","reason":"...","direction":-1|0|1,"strength":"low|medium|high","source":"https://..."|null,
 "stocks":["..20 at most"],"stocks_total":1,"stocks_without_prices":["IOC"]}]}
// A link is a rule written by hand, never a forecast, and `strength` is a judgement. `direction` 0 is unclear. `source` is
// where the reason comes from. `stocks_without_prices` are named by a rule, but this app has no prices for them.

// DailySourceStatus: the daily prices that the worker collects. Dates are sessions. One is expected from 08:00 IST
// the next day, and "late" means that the expected one is not complete. "rows" and the rejected rows are those of
// the last complete session. "problem" is set when a year has no holiday list, and then the gaps are not known.
{"source":"sample|nse|bse|announcements","synthetic":false,"collecting":true,"on_screen":true,"last_complete_session":"2026-12-21"|null,"expected_session":"2026-12-22"|null,
 "late":true,"gap_count":1,"gaps":[{"day":"2026-12-22","status":"waiting|missing|failed","detail":str|null}],"rows":2100,
 "rejected_rows":1,"rejected":[{"line":7,"symbol":"INFY","reason":"..."}],"updated_at":"ISO"|null,"problem":str|null}
// "collecting": the worker asks for each new day. "on_screen": these are the prices that the app shows.
// MacroSeries. "day" and "value" are null before the first collection. "old": there should be a newer value by now.
// "known_at" is when this app got the newest value, not when it was published, so never backtest with these.
{"id":"DGS10","title","group":"rates|commodities|currency|inflation|india","unit":"%","every":"day|month","owner","day":"date"|null,
 "value":4.1|null,"previous":4.0|null,"recent":[4.0,4.1],"known_at":"ISO"|null,"old":false}
// Backfill. "sessions" is null until the worker has looked, and "not_ok" counts the days without a good file.
{"id","source":"sample|nse|bse","start":"date","end":"date","status":"queued|running|done|failed|cancelled","stopping":false,
 "sessions":240|null,"done":60,"not_ok":1,"error":str|null,"created_at","updated_at"}

// Layout: a saved screen, without stocks or orders. "panels" may name one that this version lacks: skip it and say so.
// Null in "chart" keeps what is on the screen. A share is a percent of its group.
{"version":1,"name":"Morning","panels":["watchlist","orders"],"sizes":{"columns":{"left":19,"centre":58,"right":23}},
 "chart":{"timeframe":"1d"|null,"style":"candles|line"|null,"indicators":{"rsi":true}},
 "sections":null|{"left":["markets","movers"],"dock":["positions","orders"]}}
// "sections" may hold "integration": ["vibe_factors"], the screen that the Integrations panel opens on.
// "sections" says what stands in each place of the screen, in order. What it doesn't name is hidden. A layout from before
// this field has none, or null: the places stay as they are. The screen of an integration is a tab named "integration_<id>".

// Workspace: how one person arranged the app. Other people of the organisation never see it
{"arrangement":null|{"sections":{"left":["markets"],"dock":["orders"]},"sizes":{"columns":{"left":19,"centre":58,"right":23}}},
 "columns":{"screener":["last","sector"]},                                    // a table that isn't named shows what fits
 "watchlists":[{"name":"Banks","symbols":["HDFCBANK"]}],                      // 20 at most, with 100 stocks each
 "screens":[{"name":"Dips","exchange":"NSE"|"BSE"|null,"text":"","sector":"Banks"|null,"presets":["oversold"],"sort":"rsi_14",
             "descending":false}],                                            // 30 at most
 "display":null|{"time_zone":"Asia/Kolkata"|null,"numbers":"indian"|"western"|null,"first_market":"NSE"|"BSE"|null}}
// "display" is how this person reads times and numbers, and the market that opens first. A null in it, or none, takes the
// company's value from /company-settings. It changes no time, amount or day in an answer of the API.

// OverviewData
{"meta":DataMeta,"breadth":{"advances":0,"declines":0,"unchanged":0},
 "sectors":[{"sector":"IT","change_pct":0.4,"members":4}],
 "movers":{"gainers":[Mover],"losers":[Mover]},"index":{"name":"Equal-weight universe","points":[{"date":"...","value":100.0}]}}
// Mover {"symbol","name","close","change_pct","spark":[..20 closes]}

// MarketRegime. `get_market_regime` has the same data
{"state":"bullish|bearish|sideways|volatile|unknown","index":"Equal-weight universe","trend_pct":3.1|null,
 "volatility_pct":0.84|null,"usual_volatility_pct":0.79|null,"volatility_ratio":1.06|null,"sessions":272,"members":40,"meta":DataMeta}
// Fixed rules on the overview's index, from closes up to `as_of` only. `meta.as_of` is the session used. It describes, it doesn't forecast.
//   trend = index / its 100-session average - 1. volatility = standard deviation of the last 20 daily moves; usual = its median
//   over the last 252 sessions. Checked in this order, so volatile wins over a trend:
//   volatile: volatility >= 1.5 x usual | bullish: trend > +2% | bearish: trend < -2% | sideways: the rest
//   unknown: under 100 sessions of history. The figures are then null, and `meta.as_of` too if there is no session at all.
//   A past day with real prices still holds today's stocks, not those that left the market since. `meta.issues` says so.

// ScreenerData. `total` counts the rows of every page
{"rows":[{"symbol":"ZELQORA","name":"...","sector":"IT","last":101.5,"change_pct":0.42,"volume":1200,
 "volume_ratio":1.8|null,"delivery_pct":61.2|null,"rsi_14":55.1|null,"sma_50":98.2|null,"high_52w":120.0,"low_52w":80.5}],
 "total":40,"flows":{"fii_net_cr":-1234.5,"dii_net_cr":987.0}|null,"meta":DataMeta}
// From daily bars up to `meta.as_of` only, adjusted as `meta.adjusted` says. `change_pct` is from the stock's previous close.
// `rsi_14` is Wilder's over at most 400 days, null under 15 sessions. `sma_50` is null under 50 sessions. The 52-week high
// and low use the day's high and low of the last 365 days, or since listing. A stock with no price in the newest session
// or none before it has no row, and `meta.issues` names it. `volume_ratio` is the volume over the mean of the 20 sessions
// before it, null under 21 sessions. `delivery_pct` is the percent of the traded shares that were delivered, and `flows` what
// foreign and Indian institutions bought less what they sold in the whole market, in crore rupees. Nothing loads these two
// for real prices yet, so there they are null. With sample prices they are made up, under the same `meta.synthetic`.

// AnnouncementList: what a company told NSE. "category", "subject" and "attachment" are untrusted text.
{"symbol":"INFY","announcements":[{"date":"2026-12-21","category":"Board Meeting","subject":"...","attachment":null|"https://..."}],
 "meta":{"source":"...","as_of":"ISO","synthetic":false,"rejected":0,"issues":[str],"loaded":true}}
// It comes from the files of `oq sync-announcements`. With none, it is a made-up sample beside sample prices. Beside real
// prices the list is then empty, with "loaded":false and the reason in "issues", and the service says `not_configured`. "rejected" counts the invalid rows
// of the files. They hold a day and no time, so a row counts as public from the end of its day in India, or from when its
// file was written if that was earlier.

// AnnouncementFeed {"announcements":[as above, and "symbol"],"more":bool,"meta":as above}. "more" says that older ones are left out.

// StockTimeline: what happened to one stock in the last 90 days. "title", "detail", "source" and "url" are untrusted text.
{"symbol":"INFY","items":[{"id":"announcement:9f...","kind":"announcement|news|price_move","date":"2026-12-21","time":"ISO"|null,
  "title":"...","detail":"..."|null,"source":"...","url":null|"https://...","synthetic":false}],
 "more":false,"meta":{"as_of":"ISO","days":90,"large_move_pct":5.0,"synthetic":false,"issues":[str]}}
// It is joined at each read from what is stored already, so an item is there once and keeps its "id". "date" is the day in
// India. An announcement and a close have no time, so "time" is null. A price move is a close at least `large_move_pct` away
// from the one before, or the live price of a day without a close yet. News is there when a rule links it to the stock, with
// the strongest reason in "detail". Each made-up item has its own `synthetic:true`, and there is none beside real prices. A
// source that can't be read is named in "issues", and the others still show.

// BacktestSpec
{"strategy":"momentum|mean_reversion|equal_weight","symbols":[]|null,"start":null,"end":null,"lookback":126,"top_n":5,
 "rebalance_days":21,"initial_capital":1000000,"costs":"zerodha","slippage_bps":5}
// BacktestReport: {"spec","metrics":{"net_cagr","gross_cagr","net_sharpe","net_max_drawdown","annual_turnover","cost_drag",
//   "total_cost_inr","final_net_value"},"costs":{"brokerage","stt","exchange","sebi","gst","stamp_duty","slippage","dp"},
//   "equity":[{"date","gross","net","benchmark"}],"folds":[{"fold","test_start","test_end","net_return","benchmark_return","net_sharpe"}],
//   "warnings":[str],"meta":DataMeta,"engine":"quick|paper","strategy_version":1|null,"figures":{}|null,"run_card":{}|null,
//   "trades":[{"symbol","quantity","entry_day","entry_price","exit_day":"date"|null,"exit_price":null,"charges",
//   "net_profit":null}]|null,"trades_left_out":0,"closed_profit":null}
// "trades", "trades_left_out" and "closed_profit" come with "paper" only: "quick" has null, 0 and null, and a run saved
//   before the list was kept has none of the three. Their money is decimal text, as in the paper account whose ledger
//   they are read from.
//   They are in the order they ended; those still held come last, with no exit. Each sale is one trade, also one of
//   part of a holding. "entry_day" is the first buy and "entry_price" the average of the buys, to the paisa, in the
//   shares of the exit when a split or bonus came between. "charges" (of the sale and the buys of its shares) are
//   taken off in "net_profit", and slippage is in the prices. At most the newest 1,000 trades are listed;
//   "trades_left_out" counts the others.
// "closed_profit" is what the account made on the shares it gave up, after their charges: "net_profit" of every closed
//   trade, listed or not, plus the gain or loss on parts of a share paid in cash at a split or bonus, which are in no
//   trade. When a split left no whole share, the buy charges are taken off there too. So it need not equal the sum of
//   the listed "net_profit".
// BacktestJob = {"id","created_at","state":"queued|running|done|failed|canceled","strategy","progress":{"done","total"},
//   "cancel_requested":false,"error":null}
// BacktestRun = BacktestJob and "report":BacktestReport|null;  summary = {"id","created_at","strategy","metrics","synthetic"}

// StockForecasts {"symbol","forecasts":[ForecastView],"without":[{"model_id","horizon","as_of","made_at","reason"}],"models":[ForecastModel],"synthetic"}
// ForecastHistory {"symbol","horizon","forecasts":[ForecastView],"models":[ForecastModel],"synthetic"}
// ForecastRankings {"horizon","as_of":null,"model":ForecastModel|null,"held_back":bool,"bearish_tested":bool,"bullish":[{"rank","score",
//   "forecast":ForecastView}],"bearish":[..],"nearest":[ForecastView],"considered":40,"left_out":{"direction_unclear":3},"without_forecast":0,"synthetic"}
// ForecastView {"id","symbol","model_id","model_retired":bool,"horizon":5,"as_of":"date","target_day":"date","made_at","late":bool,
//   "probability":0.57,"probability_target","probability_loss","target":0.03,"loss":0.03,"expected_return","round_trip_cost",
//   "net_expected_return","reasons":[{"measure":"The price change over 20 sessions","effect":"raised|lowered"}]|null,"breaks_at":106.0,"watched":true,"left_out":str|null,"result":"waiting|right|wrong|none","actual_return":null,"synthetic"}
// ForecastModel {"id","stage":"candidate|shadow|active|retired","approved":bool,"trained_until":"date","synthetic","test":ModelTest|null,"track_record":TrackRecord}
// ModelTest {"sessions":312,"net_per_period":0.001|null,"low":-0.003|null,"high":0.005|null,"failed_checks":9}
// TrackRecord {"finished":132,"right":71,"right_share":0.54|null,"gain_share":0.52|null,"sessions":14,"since":"date"|null,"needed":100,
//   "enough":true,"waiting":40,"without_result":1,"late":0,"calibration":[{"low":0.5,"high":0.6,"forecasts":80,"mean_probability",
//   "gain_share","gain_low","gain_high"}]}

// OrderTicket {"symbol","side":"BUY|SELL","quantity":1,"order_type":"MARKET|LIMIT|SL|SL-M","price":null,"trigger_price":null}
// OrderView {"id","symbol","currency":"INR","side","quantity","filled_quantity","order_type","status":"OPEN|PARTIAL|COMPLETE|CANCELLED|REJECTED",
//   "state":OrderState,"average_price","charges","reason":null,"reason_code":null,"limits_version":1,"strategy_id":null,"placed_at","filled_at":null,"synthetic":true}
//   `filled_at` is the session close it last filled at, not when the app noticed. Null when nothing filled, and on orders
//   that filled before it was kept. `currency` is that of its prices and charges.
// AccountSnapshot {"cash","equity","starting_cash","realised_pnl","unrealised_pnl","charges_paid",
//   "balances":[{"currency":"INR","cash","equity","starting_cash","realised_pnl","unrealised_pnl","charges_paid"}],
//   "total":null|{"currency":"INR","equity","cash","holdings","rates":[{"currency":"USD","rate","as_of","source","synthetic"}]},
//   "positions":[{"symbol","currency":"INR","quantity","average_price","last_price","market_value","unrealised_pnl","sellable_quantity",
//     "priced_on":"date"|null}],
//   "orders":[OrderView],"limits":RiskLimits,"trading_state":"ACTIVE|REDUCING|HALTED","trading_state_reason":null,
//   "kill_switch":{"engaged":false,"reason":null},"synthetic":true,"as_of":"date"}
// kill_switch.engaged is true exactly when trading_state is HALTED.
// `balances` has one entry for each currency the account has, rupees first, with every amount in that currency. The six
//   amounts beside it are those of the rupees again. Only `total` adds currencies up, and a client must not. It is null for an
//   account with rupees only. `cash` and `holdings` add up to its `equity`, which the risk limits go by, and `rates` says by which
//   rate, from when and from whom. `priced_on` is the session of `last_price` of a share outside India, and null for an Indian one.
//   An account has dollars only where US shares are on, or were. An order in another currency is paid from the cash in that currency alone: with too
//   little of it the order is refused with `INSUFFICIENT_CASH`, and without an exchange rate with `NO_EXCHANGE_RATE`, because the
//   limits are in rupees and count the whole account.
// RiskLimits {"version","max_order_value","max_quantity","max_position_pct","max_sector_pct","max_gross_exposure_pct",
//   "max_open_positions","max_daily_loss","max_drawdown_pct","price_collar_pct","circuit_band_pct","tick_size",
//   "max_orders_per_second","max_auto_fills_per_strategy","max_price_age_sessions","instrument_rules"}
// RiskView {"limits_version":1,"limits":[LimitUse],"exceptions":["SYMBOL"],"trading_state","trading_state_reason","synthetic","as_of"}
// LimitUse {"name":"max_daily_loss","unit":"inr|percent|count","limit":"30000.00","used":"1200.00"|null,"used_pct":4.0|null,"subject":str|null}
//   Holdings and waiting buys count, as in the checks. `used` is null for a limit on each single order. `used_pct` is rounded
//   down, so 100 means the limit is reached. `subject` is the stock, sector or strategy that uses the most. `exceptions` are
//   the stocks with rules of their own.
// PaperPerformance {"since":"date","as_of":"date","sessions":3,"points":[{"date","equity":"100000.00","benchmark":100.0|null}],
//   "total_return":Metric,"max_drawdown":Metric,"volatility":Metric,"sharpe":Metric,
//   "benchmark":{"name","note","total_return":Metric},"excess_return":Metric,"source","synthetic"}
// Metric {"value":0.05|null,"reason":str|null}. `value` is a fraction, and `reason` says why it is null: a return and a fall
//   need 2 sessions, `volatility` and `sharpe` 21. `equity` is what the account recorded at that close, after charges, and is
//   never worked out again from later prices. It is the whole account in rupees. `max_drawdown` is 0 or below. `volatility` and `sharpe` are for 252 sessions,
//   with a risk-free rate of 0. The benchmark holds every stock listed today in equal weight, rebalanced daily, without charges,
//   from 100. `excess_return` is `total_return` less the benchmark's.
// Only the entries of your own organisation. The numbers run through all of them, so they have gaps where another organisation has some.
// "actor" of a sign-in or sign-out is the session it began or ended, "session:asha:1a2b3c4d". A refused one is "anonymous", or
// "anonymous:asha" when that name exists.
// AuditEntry {"seq","at","actor":"session:1a2b3c4d/chat","action":"order.place","reason":null,"limits_version":1|null,"trace_id":null,"orders":[AuditOrder],
//   "user":"ravi"|null,"user_change":{"role_before":"viewer"|null,"role_after":"trader"|null,"done":["turned_off|turned_on|new_password|temporary_password|new_email"]}|null,
//   "integration":"Factor lab"|null}
// "user" is whose account or sign-in it is about. "user_change" is there when an admin asks and a user was added, changed or
//   removed: a role is null on the side that has none, and on both when it stayed the same.
// "integration" is the title of the one that was turned on or off or got new settings.
// AuditOrder {"id":str|null,"symbol","side","quantity"}: what the entry is about, as it was after the change. `id` is null for
//   a draft, whose order only an admin sees. A sign-in, a stop and a change of limits have none.
// Books = "ok|pending|differences|unreadable|unknown"
```

Forecasts are saved by the worker each evening, and the API only reads them:

- `probability` is the chance of a gain before costs, bought at the next open and sold at the close of `target_day`. Chances,
  shares and returns are fractions.
- A track record is of one model. It counts each forecast made in time whose result is known, also those that a limit kept out of
  the ranking. `right`: a gain followed a chance of 50% or more, or none followed a lower one. `gain_share` is how often a gain
  followed at all, so compare `right_share` with it. Many forecasts end on the same day, and `sessions` counts the days.
- `test` is what the model did on past sessions it was not trained on, before its first forecast: what its picks made on average
  over one horizon after costs, with 90% confidence, and how many of the checks for approval it failed. It is no track record.
- `reasons` are the inputs that weighed most in `probability`, strongest first. They say how the model got there, not why the
  price will move. Empty: the model gives every stock the same chance. Null: the forecast didn't keep them.
- `breaks_at` is the price that would prove the forecast wrong: `loss` against its direction, from the close it starts from. A
  `watched` forecast is checked against every live price until its last day, and each organisation gets a message under Alerts
  when the price has been there. Late ones, those a limit kept out and, with real prices, those of a model on trial aren't.
- `enough` is false below `needed` (100) finished forecasts. Say then that the track record is too short.
- Results come from the app's prices at each new session and are not stored. `result` is `none` when nobody could trade the stock
  or a price is missing.
- When several models have a forecast, the `active` one comes first, then `shadow`, then `retired`. Mark a retired model's
  forecast wherever it shows.
- With real prices only forecasts from real prices are read, with sample prices only sample ones.
- 503 `unavailable` when the forecast package can't be loaded, as on a Mac without `libomp`.

Chat stream. Each line is `event: <type>` and `data: <json>`:

- `conversation` `{"id"}` first
- `token` `{"text"}` repeated
- `tool_start` `{"call_id","name","arguments"}`
- `tool_end` `{"call_id","name","ok":true,"result":ToolResult}` or `{"ok":false,"error":"plain sentence"}`
- `done` `{"message_id"}` or `error` `{"message"}` last

One answer stops at `CHAT_MAX_STEPS` rounds of tools, `CHAT_MAX_TOKENS` or `CHAT_TOTAL_TIMEOUT_SECONDS`. The
first two end with an answer from what was found and a sentence saying so, the last with an `error`.

An answer that the person stopped, or left, is saved with a sentence that says so. In both modes a `summary` in the
stream and in a saved chat has plain dates and rupees and no ids. The model gets the tool's own words.

With no Gemini key the chat runs in `commands` mode. Plain questions work there: fixed rules
(`harness_api/chat/understand.py`) pick the tools, and the answer is worded from their data (`chat/script.py`). What the
rules can't place gets an answer that says so, naming no setting, since customers read it too. A message may hold up to 4 asks: each gets its tools and its answer in
order, and what was left out is named. An order is still read from the whole message, never from a part of it. Text from outside is never repeated in such an
answer, only shown in the tool's `data`. These commands work in both modes: `/help`, `/market`, `/quote ZELQORA` (or `quote ZELQORA`),
`/price RELIANCE`, `/forecast RELIANCE`, `/backtest momentum`, `/replay momentum`,
`/portfolio`, `/buy INFY 10`, `/sell INFY 10`, `/news`, `/impacts [SYMBOL]`, `/services`. Same registry, same stream.
 The sample companies are made up, so with sample prices a real one, such as RELIANCE, gets no price.
With a key, the model's words are sent sentence by sentence. Each is checked first, and one that gives a chance no tool
result or earlier message holds ("82%", "0.82", "4 in 5", "eighty percent") is replaced by a sentence that says so; in a table,
only the cell is. A price move, a discount or a charge is no chance. A chance that the person wrote may be repeated only to turn
it down or to call it theirs. A plan, a suggestion and a screen with a search text say back the model's words, so they prove no
figure. A string in a call's `arguments` with such a chance is sent and saved as `left out, as no tool gave it` (the person's own
figure stays); the tool gets it unchanged, and its result may say it back. The check reads wording, so it can miss a chance.
An answer that fails or is stopped loses its unfinished sentence. When the finished answer leaves out the track record of a
forecast, the app adds it. The app's own words, and `commands` mode, aren't checked.
`propose_alert {symbol, condition, level}` and `propose_watchlist_change {action, symbols}` change nothing. Their data is
`{"proposal":{"kind":"alert","symbol","alert":{"name","instrument_id","trigger"}}}` or
`{"proposal":{"kind":"watchlist","action":"add"|"remove","symbols"}}`. The web app shows a card, and the person's press calls
`create_alert` with `alert`, or changes the watchlist in the browser. The chat may use them only when the person's own
message is about an alert or the watchlist, and it can never call `create_alert` itself.

`screen_stocks {text, sector, presets}` finds stocks with the filters of the screener. The model only picks the filters:
`presets` of `gainers`, `losers`, `oversold`, `overbought`, `above_sma`, `near_high`, `high_volume` (over 1.5 times the usual
volume) and `high_delivery` (over 60% delivered). Code finds the stocks, from the same figures as `/market/screener`. Its data is
`{"filters":{"text","sector","presets"},"sort":{"key","descending"},"matches","rows":[at most 10 ScreenerRow],"total","flows","meta"}`,
where `sector` is written as in the rows. The web app shows the filters on a card that opens them in the screener, to change or
save. `packages/harness/tests/screen_cases.json` keeps the filters of the chat and of the screen the same.
With no model, the fixed rules don't use this tool yet.

`get_daily_leads {day?}` gives the data of `GET /leads`, and `get_lead_record {limit: 1-50}` that of `GET /leads/record`. Both only
read what the worker saved. A viewer, a goal and a person's own assistant (MCP) may use them, as they may `screen_stocks`. The
titles of sources are marked as text from outside. With no model, "What are today's leads and why?" and "How did past leads do?"
use them, and so does the fixed summary of a goal.

A tool in the chat needs the same role as in `POST /tools/{name}`.

In both modes, a `simulate` tool runs only when the person's own message in this turn asks for it.

Slash commands work in both modes. `/buy X 10 limit 1500` and `/cancel ID` also exist. Demo symbols are
invented (for example `ZELQORA`), so real tickers are unknown until a real provider is set. The stream
sends a `: still working` comment line every 15 seconds.

```jsonc
// ChatMessage {"id","role":"user|assistant","content","tool_calls":[{"call_id","name","arguments","ok","result"|"error"}],"created_at","attachments":[{"id","name","media_type","size"}]}
// Conversations list {"conversations":[{"id","title","created_at","updated_at"}]}
// OrderTicket also takes "client_order_id". It is required when you place an order. OrderView also has "price","trigger_price".
// OrderView "synthetic" is null only on an order confirmed from a draft before the field existed.
```

- The web app builds its backtest form from the `input_schema` of `run_backtest` in `GET /api/v1/tools`: the
  choices of `strategy` and `costs`, and `minimum`, `maximum` and `default` of each number.
- `replay_backtest` (`packages/backtest`) takes the arguments of `run_backtest` without `costs`, because it always takes
  the charges of each day. It sends the orders of the strategy through a paper account of its own, with the default
  risk limits, and never touches yours. It runs in the same worker processes, time limit and rate limit, and nothing is
  saved. Its data is `{"spec","metrics","warnings",...,"orders_filled","orders_refused","stopped_on","equity":[{"date","value"}]}`.
- Shares can't be sold on the day they were bought. From the next day on they can (T+1), also before that day's close.
  `sellable_quantity` is what an order placed now can sell.
- A `client_order_id` works once. Used again with a different order it gives 409 `conflict` and places nothing. When its order is too old to be kept (newest 1000), a repeat gives 400 `tool_error`
  and places nothing.
- A backtest that is posted runs in a worker, with whole-share orders through the paper account (`engine` is `paper`).
  Read `/{id}` or the list once a second while it is `queued` or `running`; `progress` counts sessions. A `running`
  one with `cancel_requested` ends within two seconds. `jobs` has the runs without a report: all that wait or run,
  and a day of those that failed or were cancelled. The same spec on the same prices, strategy version and code
  keeps its id for each person, and runs again only with `force`, or after it failed or was cancelled. No worker means it stays `queued`.
- `run_backtest` in the chat is the quick estimate (`engine` is `quick`) and answers at once. Its numbers differ, so
  don't compare the two. `start_backtest` and `get_backtest` are the background run.
- A backtest with charges starts on 2023-04-01 at the earliest, the first day with charge rates, and `warnings` says so
  when that is later than was asked. Earlier prices still feed the first ranking.
- `figures` and `run_card` come from `packages/backtest`; its README says what is in them. `dp` is the depository charge.
  The web app reads `orders_filled`, `orders_refused` and `orders_cancelled` (a count for each reason) and `stopped_on`
  of `figures`, its `whole_period`, and `versions`, `commit`, `uncommitted`, `result_hash` and `spec.limits` of `run_card`.
- If a risk limit stops a run before its last session, `metrics` and `folds` (and `from`, `to`, `sessions` and the other
  figures of `figures`) end on `stopped_on`. `figures.whole_period` then has every session, held stocks included:
  `{"from","to","sessions","metrics","not_defined","before_costs","benchmark","sharpe_interval"}`. It is null for any
  other run, and missing from runs saved before this. `equity` always has every session. `replay_backtest` has
  the same `whole_period`, and `get_backtest` gives `stopped_on` and `whole_period` beside its metrics.
- `figures.lookahead` says whether the strategy version reads future prices: `[]` when nothing was found, null when there
  were too few prices to check, else `[{"day","scrambled_after","symbols","error"}]` and the first of `warnings` says so.
- Backtest metrics are fractions (0.12 is 12%) and can be null. `change_pct` and `max_position_pct` are percentages.
- Status codes: unknown symbol 404 (400 inside a tool or backtest), finished order cancelled again 409 (so is one whose
  outcome isn't confirmed),
  bad input 422, `/readyz` 503 when the database is down, 429 with `Retry-After` when too fast.
- 503 `unavailable`, `core_unavailable` and `not_writer` mean nothing was changed. 503 `outcome_unknown` means the save
  may or may not have happened: show it as unknown, not failed, and read the account before sending the order again.
- Every code is in `harness_api/errors.py`, and the OpenAPI document lists for each route which ones it can send.

`status` is a short form of `state`, the exact one (`harness.orders.VIEW_STATUS`):

| `status` | `state` |
|---|---|
| `OPEN` | `INITIALIZED`, `SUBMITTED`, `ACCEPTED`, `CANCEL_PENDING`, `UNKNOWN` |
| `PARTIAL` | `PARTIALLY_FILLED` |
| `COMPLETE` | `FILLED` |
| `CANCELLED` | `CANCELED`, `EXPIRED` |
| `REJECTED` | `DENIED` (by our own limits), `REJECTED` (by the venue) |

## Real-time analysis (`packages/analysis`)

Tools: `get_quote`, always there, and while the integration `live_analysis` is on `get_live_analysis`, `scan_live_analysis`, `get_analysis_events`. Chat commands `/analyze SYMBOL` and `/scan`.
The fields of `Analysis` and `Event` are in `harness_analysis/types.py`. `status` is `live`, `stale` or `closed`.
The summary of `get_live_analysis` names the newest candlestick pattern, if there is one.
A score describes past prices. It is not a forecast, not advice, and never places or drafts an order.
`LIVE_SAMPLE_TICKS_PER_SECOND` (default 40) sets the made-up price feed; 0 turns it off.

## Alerts (`packages/monitoring`)

The API checks alerts on the live prices and keeps them in `MONITORING_DB`, an SQLite file. Every later organisation has a file
of its own beside it, `monitoring-<id>.db`. The channels in the settings are the first one's. An admin sets those of their own organisation
with the routes below. Alerts are tools, run with
`POST /api/v1/tools/{name}`; `data` is what the table says. Trader rights, but for the two lists.

| Tool | Arguments | `data` |
|---|---|---|
| `create_alert` | `AlertSpec` | `{"alert":Alert}` |
| `list_alerts` | `{"status"?,"instrument_id"?,"limit"?}` | `{"alerts":[Alert]}`, newest first, without deleted ones |
| `set_alert_enabled` | `{"alert_id","enabled":bool}` | `{"alert":Alert}` |
| `delete_alert` | `{"alert_id"}` | `{}` |
| `list_notifications` | `{"unread_only"?,"before_seq"?,"limit"?}` | `{"notifications":[Notification],"unread":int}`, newest first |
| `mark_notifications_read` | `{"notification_ids":[str]}` | `{"changed":int}` |
| `list_audit_log` | see `GET /api/v1/tools` | who changed an alert |

```jsonc
// AlertSpec {"name","instrument_id":"NSE:INFY","trigger":{"kind":"price_level","side":"above|below","level"}
//   |{"kind":"percent_move","direction":"up|down|either","pct","window_seconds"?}|volume_jump|indicator|stale_feed
//   |{"kind":"forecast_change","points"?:10},
//   "severity"?,"channels"?,"repeat"?:"once|every","expires_at"?,"quiet"?, ...}
// Alert = AlertSpec with every field, and {"id","status":"active|paused|done|archived","created_at","fired_on_sample":bool}.
//   Decimals are text. A sample price fires a "once" alert once but leaves it active, since it still waits for a real price.
// Notification {"seq","id","kind","title","body","severity":"info|warning|critical","instrument_id":str|null,"ref_id":str|null,
//   "is_sample":bool,"created_at","read_at":str|null}. `title` and `body` can quote outside text: show them as plain text.
```

- Without `channels`, an alert goes to `in_app` and to each channel that is set up when it is made: `telegram`, `email`,
  `webhook`. With none set up, nothing leaves the app.

| Where they go: method and path | Body | Returns |
|---|---|---|
| `GET /api/v1/alert-targets` | | `Targets = {"targets":[{"channel":"email\|webhook\|telegram","available":bool,"set":bool,"enabled":bool,"confirmed":bool,"shown":str\|null}]}` |
| `PUT /api/v1/alert-targets/email` | `{"address"}` | `Targets`. Mails a code there. No alert goes to it before the next call |
| `POST /api/v1/alert-targets/email/confirm` | `{"code"}` | `Targets`; 409 for a wrong code |
| `PUT /api/v1/alert-targets/webhook` | `{"url"}` | `Targets` with `signing_key`, shown this once. 409 for an address in a private network |
| `PUT /api/v1/alert-targets/telegram` | `{"bot_token","chat_id"}` | `Targets` |
| `PATCH /api/v1/alert-targets/{channel}` | `{"enabled":bool}` | `Targets`; 404 when it isn't set |
| `DELETE /api/v1/alert-targets/{channel}` | | `Targets` |
| `POST /api/v1/alert-targets/{channel}/test` | | 204 once a message arrived; 409 says why it didn't |

- For an admin, and changes need a login under 5 minutes old. What sends a message or looks up an address is limited to 5 a minute.
- What was given is encrypted with `ALERT_TARGETS_SECRET` and no answer has it again; `shown` is the address, the host or the chat. Without
  that key nothing can be set (409, `available` is false).
- E-mail leaves through the server's own mail server, so nobody names a host. A webhook must be https and on the public internet. That is
  looked at when it is saved and again at every send, which goes to the address that was checked, and redirects are not followed.
- The first organisation's own target takes the place of the one in the settings.
- `event` alerts hear of each newly loaded announcement (`"kinds":["announcement"]`, with its category as a tag) and each newly stored story
  (`"kinds":["news"]`, with its category as a tag, for the stocks in its `impacts`), within about 30 seconds and once each, also after a
  restart. What was there before the alert never fires it, nor does a story older than 6 hours or an announcement older than 5 days. They are
  linked to NSE shares only, so another exchange's `instrument_id` is refused (400). What comes from sample announcements has `is_sample`
  true and `[SAMPLE]` in the title, and never ends an alert that waits for real ones. Sample headlines fire nothing.
- `forecast_change` alerts need an NSE `instrument_id` (another is refused, 400). Within about 30 seconds of a new forecast that the app
  shows, of any horizon, it is compared with the one before it. The alert fires when the direction turned (`expected_return` of 0 or more
  is a rise, below 0 a fall) or `probability` moved by `points` percentage points or more. Nothing fires when the one before is by another
  model or more than 14 days older. It fires at most once for each horizon and session, also after a restart. Each new forecast is looked at
  once: one that was looked at before the alert was made, or while it was off, never fires it, nor do those there at the very first look.
  A late forecast and one by a model that was not in use don't count; one that a limit left out does. It needs no live prices.
- `daily_loss` alerts look at the paper account that the organisation shares, never at a trader's own, every 30 seconds and fire once a session. The loss of a session counts until
  the next one opens, because with daily prices it is known only after the close.
- On sample prices without the live feed, alerts that need a price are refused (400), and the `monitoring` service says `not_configured`, so
  the web app keeps price alerts in the browser.
- With real daily prices and no live ones (no live source has its key in `.env`), the worker checks alerts once each evening, after the day's prices load, and never on the prices
  of an earlier session. It takes `price_level`, `percent_move` without `window_seconds`, and `volume_jump` with `"interval":"1d"`, which is
  the day's volume beside the average of the last `lookback_bars` sessions. Others that need a price are refused (400), and so is `1d` for volume on live prices.
  A rule fires at most once for each session. The title and body name the day of the close, and the body has what the company told NSE that
  day. An alert whose `expires_at` is before the evening check misses that day's close.
- One process checks and sends, held by a lock beside the file. On sample prices, times are those of the sample clock.
- From the chat, alerts can be read but not changed.

## When paper orders fill

- With sample prices and `PRACTICE_FILLS` (on by default), a waiting order fills at the first sample price that is newer
  than it and that it takes, within seconds for a market order. While the market is shut, that is a practice session on
  the last trading day. Every fill passes the risk limits and the kill switch again. When no sample price comes, the
  order is tried at the next close, as below. Real prices never fill an order this way.
- `fills_in` and `fills_on` of an `OrderView` say where the order is tried next, or where it filled: `CLOSE`, `DAY` (a
  trade while the market is open) or `PRACTICE`, and the day. `fills_in` of `AccountSnapshot` is where an order placed now
  is tried first. Shares can't be sold in the session they were bought in, so such a sale waits for the next one.
- In a practice session an order can be placed on a day without a session. It is then for the next one.
- Otherwise an order is tried at the next close. It never fills when it is placed: it comes back `OPEN` (or `REJECTED`).
  If it doesn't fill there it ends: `CANCELLED`, with the reason. Placed in the last half hour of a session (from 15:00
  IST on a normal day) or later, it is for the next session. Screens should then say "waits for the next session's close".
- On a day without a session an order is `REJECTED` with `reason_code` `NO_SESSION`. The reason names
  the holiday and the next session. Weekends count too, and so does a year with no holiday list,
  unless the prices are sample prices.
- With `MARKET_PROVIDER=bhavcopy` and `INSTRUMENTS_FILE`, tick, lot and price band are those of the day
  the order is for (`TICK_SIZE`, `LOT_SIZE`, `CIRCUIT_BAND`), and a stock that isn't in the file is
  refused (`NOT_TRADABLE`). A narrower band in the account's limits still counts. Without the file,
  the account's limits count alone.
- Each fill pays the delivery charges of its exchange and day, each item rounded to the paisa. The DP charge
  is taken once for each stock and day. An order for a day without charge rates gives 400 `tool_error` with the reason,
  and nothing is placed. The rates start on 2023-04-01 for NSE and on 2022-12-01 for BSE.
- A split or bonus changes the shares held from the morning of its ex-date, pays cash for any part of
  a share, and cancels the orders placed before it (`reason_code` `CORPORATE_ACTION`).

## Change a waiting order

`PATCH /api/v1/paper/orders/{id}` takes a new `quantity` (shares in all), `price` and `trigger_price`. What is left out
stays; the stock, side and type never change.

- It is one step. A fill or a cancel at the same moment comes before it or after it, and the answer says which.
- Every risk limit and the kill switch are checked again, without counting the order twice. A refusal is 409 `conflict`
  with the reason, and the order waits on unchanged. One for a loss limit also stops trading, as for a new order.
- A changed order is as new: no price from before the change fills it, and a change in the last half hour of a session or
  later is for the next one.
- 404 for an order that isn't there, 409 for one that no longer waits, 422 for a price that its type doesn't take.
- After a change, the `client_order_id` with the first values gives 409 and places nothing.

## Whose paper account

An organisation has one paper account that everyone shares. That is the default, and nothing changes for an organisation until an admin
sends `"own_accounts":true`. Then:

- **Who trades where.** Each trader and admin with a login of their own has an account of their own, new, with the usual starting cash.
  Everyone else uses the shared one, which stays as it was: viewers, the token, and the nameless login. The account comes from who is
  signed in. No request names one, and a trader whose account can't be found gets 503, never the shared one. An order that was sent just
  before the change gets 409.
- **What a colleague sees.** Nothing of it, an admin neither: every `/paper` route, tool, goal and MCP key works on the caller's own
  account, and an order or draft of somebody else is 404. The activity log leaves out what was done in a colleague's account, except
  for an admin. The status page tells of the daily check of the caller's account.
- **Limits** are one set for the organisation, copied to each account with their `version`. The shared account's are the first ones.
- **The total.** Besides, all accounts together may hold `max_at_stake` (holdings and waiting buys, in INR; ₹1 crore unless an admin
  sets it) and lose `max_day_loss` in a session (₹3 lakh). A buy over that is refused with `COMPANY_EXPOSURE` or `COMPANY_DAILY_LOSS`,
  and a waiting one is checked again before it fills. Sells go on. The reason doesn't say what the others hold. Two orders at the same
  moment can't both pass. An account counts with the prices it was last saved at.
- **A stop** by anyone who may trade stops every account, also one that opens later. One that misses it, because it isn't open just then
  or the organisation is back at one account for a while, takes no order through it: its waiting orders are cancelled when it is used
  again, also after trading was started. `ACTIVE` by an admin starts them all again, but not one whose own loss limit or books stand in
  the way. `REDUCING` by a trader makes the others stricter, and never freer. A loss limit stops only the account that reached it.
- **Reset** is for the caller's own account.
- **Someone who leaves** keeps a closed account: it is as it was at that moment, nothing in it can change or fill, it is in no total, and
  it is in the download of the organisation. Someone new with the same name gets a new one. A user who is turned off keeps theirs open.
- **Back to one account** with `"own_accounts":false`: everyone uses the shared account again, and the others wait as they are. Limits
  and stops go on holding for all.

## Practise with US shares

Off for every organisation until an admin sends `"on":true`, and then nothing here differs from an India without a US beside it. The
shares, their prices and the exchange rate are made up, so the server must have `US_SAMPLE_MARKET=true` and made-up Indian prices too;
without them `available` is false and `why_not` says why. While it is on:

- **What there is.** Two exchanges, `NYSE` and `NASDAQ`. Their shares are in `/market/instruments`, `/market/search`, `/market/listings`
  and `/market/bars` (daily prices only), and in the chat. They are not in live prices, alerts, rankings, forecasts, leads, the
  screener or backtests. Nobody in another organisation sees them.
- **Dollars.** Each account gets 10,000 made-up dollars, once, when it is used next. A US order is paid from them alone, and an Indian one
  from the rupees alone. The two never change into each other. The limits stay in rupees and count both, with the dollars at the rate
  in `total.rates`. So does the daily loss, also what the rate alone adds or takes. Performance shows the dollars as cash put in, not as
  profit.
- **Each market by its own days.** A US order is for the next close in New York and fills at that close or ends, whatever the hour in
  India. `fills_on` is the day in New York, and `NO_SESSION` names the holiday there, or the
  weekend: until about half past ten on a Monday in India it is still Sunday there. The half hour before a close counts there too.
  There are no fills between closes. Price steps, charges and the calendar are those of the US. The rates of its charges end
  with 2026, and an order for a day after that gives 400 and places nothing.
- **Selling.** A US share can be sold on the day it was bought. An Indian one can't.
- **The day of the account** is the Indian one: the daily loss starts again with each Indian session.
- **The stop button** stops both markets and cancels what waits in both. So does a loss limit.

Switched off again, waiting US orders are cancelled (`NOT_TRADABLE`) when an account is used next, and a new one is refused. The dollars
and the US shares stay in the account, each share at its last price, and can't be traded until it is on again. The Indian side goes on.

```jsonc
// MarketNow. `code` is the part of a symbol before the colon; NSE symbols leave it out
{"code":"NYSE","name":str,"country":"US","currency":"USD","time_zone":"America/New_York","state":"open"|"closed"|"unknown",
 "holiday":"Thanksgiving Day"|null,"closes_at":"ISO"|null,"opens_at":"ISO"|null,"sample":true}
```

`state` is `unknown` in a year without a holiday list. `holiday` is set while today is one there. `closes_at` is set while it is open.
`opens_at` is the next opening, also while it is open now, and null when that isn't known. Times are UTC. `sample` says that the
prices of that market are made up here.

## Reset the practice account

`POST /api/v1/paper/reset` starts the caller's account again with `starting_cash`, from `10000` to
`100000000` rupees. It needs an admin who signed in a few minutes ago. The API token and the chat get 403.

- Waiting orders are cancelled (`reason_code` `ACCOUNT_RESET`). Shares, profits and charges start at nothing. The day's
  loss stays counted until the next session, so a reset is no way around the daily loss limit.
- Where [US shares](#practise-with-us-shares) are on, the account starts with `starting_dollars` beside the rupees, from `0` to
  `1000000`, and with 10,000 dollars when that is left out. Where they are off, sending it is 409 and nothing is reset.
- Nothing is deleted. New ledger entries of the kind `RESET` take the old balances out, `GET /paper/orders` and the audit
  log (`trading.reset`) keep what came before, and `reset_at` of `AccountSnapshot` says when it was. `orders` there and
  `GET /paper/performance` begin at the reset.
- The risk limits stay, and so does the trading state: a stopped account stays stopped until an admin allows trading.
- 409 while the books don't match.

## Login

No token ever reaches the browser. FastAPI does the login and, when `WEB_DIST_DIR` is set, serves the built web files.

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/v1/session` | | `SessionView`, always open |
| `POST /api/v1/session` | `{"name":str\|null,"password":str,"organisation"?:str\|null}` | 204 and an httpOnly, SameSite=Strict cookie `harness_session`; 202 `{"next":"code"}` and a cookie `harness_login_step` when a code is needed; 401 `wrong_password`; 403 `account_off`; 429 after too many tries, with `Retry-After`; 409 `login_off` with no password set |
| `POST /api/v1/session/code` | `{"code":str}` | 204 and `harness_session`; 401 `wrong_code`, or 401 `unauthorized` when the five minutes after the password are over. The code is six digits from the authenticator app, or a recovery code |
| `DELETE /api/v1/session` | | 204, cookies cleared |
| `GET /api/v1/session/ways?organisation=beta` | | `{"forgot_password":bool,"company":str\|null}`: what that sign-in address offers besides a password. Always open. An unknown organisation has no `company` |
| `POST /api/v1/session/forgot` | `{"who":str,"organisation"?:str\|null}` | 204, whether or not there is such an account. `who` is a name or an e-mail address. 409 when the server sends no e-mail; 429 after too many |
| `POST /api/v1/session/company` | `{"organisation"?:str\|null,"again"?:false}` | `{"url"}` of the company's sign-in, and a cookie `harness_company_step`. `again` asks there who they are, for what needs a recent sign-in. 404 when none is set up; 503 when it doesn't answer |
| `POST /api/v1/session/company/finish` | `{"organisation":str,"code","state","iss"?}` | 204 or 202 as `POST /session`. 401 when it took too long or was started in another browser; 403 `forbidden` or `account_off` when it lets nobody in, and the message says why |
| `GET /api/v1/account` | | `AccountView`: your own login |
| `POST /api/v1/account/password` | `{"current","new"}` | 204 and a new `harness_session`. Every other session of yours ends; 401 `wrong_password` |
| `GET /api/v1/account/sessions` | | `{"sessions":[OwnSession]}`: where you are signed in |
| `DELETE /api/v1/account/sessions` | | `{"ended":int}` sessions: all but the one that asks. The keys of your assistants are removed too |
| `DELETE /api/v1/account/sessions/{session_id}` | | 204; 404 when it isn't yours or has ended |
| `POST /api/v1/account/two-step` | | `{"secret","uri"}` for the authenticator app. It counts after the next call |
| `POST /api/v1/account/two-step/confirm` | `{"code"}` | `{"recovery_codes":[str]}`, ten, shown this once. Your other sessions end, and the keys of your assistants are removed |
| `DELETE /api/v1/account/two-step` | | 204, off |
| `POST /api/v1/account/recovery-codes` | | `{"recovery_codes":[str]}` in place of the old ones |
| `POST /api/v1/account/export` | `{}` | a ZIP file with the caller's own data. Needs a recent login |
| `POST /api/v1/account/close` | `{"name"}` | 204, cookie cleared. `name` is your own, typed to be sure. Needs a recent login. 409 for the last admin, for the owner, and while a backtest or research run of yours is at work |
| `GET /api/v1/permissions` | | `{"permissions":[{"key","area","label","roles":[Role],"recent_login":bool}]}`: what each role may do |
| `GET /api/v1/users` | | `{"users":[User]}` |
| `POST /api/v1/users` | `{"name","role":Role,"password","temporary"?:true,"email"?}` | 201 `User`; 409 when the name is taken |
| `PATCH /api/v1/users/{name}` | `{"role"?,"password"?,"temporary"?:true,"disabled"?,"email"?:str\|null}` | `User`. A new password or `disabled: true` signs them out. A new password for somebody else also disconnects their brokers |
| `DELETE /api/v1/users/{name}` | | 204, and they are signed out |
| `DELETE /api/v1/users/{name}/sessions` | | 204: signed out everywhere |
| `DELETE /api/v1/users/{name}/two-step` | | `User`: two-step sign-in off, for a lost phone, signed out, and their brokers disconnected |
| `GET /api/v1/invitations` | | `{"invitations":[{"id","role":Role\|null,"user":str\|null,"email":str\|null,"created_at","expires_at"}]}`: the links that still work. `user` is set on one for a new password |
| `POST /api/v1/invitations` | `{"role":Role,"email"?}` | 201 `{"id","secret":str\|null,"expires_at","sent_to":str\|null,"mail_failed":bool}`: a link for one new person. The secret is shown this once, and is null when the link went to `sent_to` by e-mail |
| `DELETE /api/v1/invitations/{id}` | | 204: the link stops working |
| `POST /api/v1/users/{name}/link` | | 201 as above: a link with which they choose a new password, which also disconnects their brokers. An earlier one stops working |
| `POST /api/v1/join/look` | `{"secret"}` | `Offer = {"organisation":{"slug","name"},"role":Role\|null,"user":str\|null}`; 404 when the link doesn't work any more. No sign-in needed |
| `POST /api/v1/join` | `{"secret","name"?,"password"}` | `Offer`. Makes the account, or sets the new password of `user`. Then sign in. 409 when the name is taken, and the link still works |
| `GET /api/v1/company-sign-in` | | admin: `{"available":bool,"redirect_uri":str\|null,"settings":CompanyLogin\|null}` |
| `POST /api/v1/company-sign-in` | `{"issuer","client_id","client_secret"?,"label"?,"domains"?:[str],"new_role"?:"viewer"\|"trader"\|null,"enabled"?:true}` | admin with a recent login: as above. Asks the provider first; 422 when it doesn't fit. Without `client_secret` the saved one stays, unless the issuer or the client id changed |
| `DELETE /api/v1/company-sign-in` | | admin with a recent login: 204 |
| `GET /api/v1/platform/organisations` | | operator: `{"organisations":[Customer],"why_no_more":str\|null}` |
| `POST /api/v1/platform/organisations` | `{"slug","name"}` | operator: 201 `Customer`; 409 when there may be no more, with the reason, or the slug is taken |
| `PATCH /api/v1/platform/organisations/{slug}` | `{"name"?,"suspended"?,"closed"?}` | operator: `Customer`. A suspended one can't sign in or trade, and nothing of it is deleted. A closed one is suspended too, and may be deleted after `CLOSED_DATA_DAYS` |
| `POST /api/v1/platform/organisations/{slug}/invitation` | | operator: 201, a link for an admin of it |
| `GET /api/v1/platform/organisations/{slug}/plan` | | operator: the `BillingView` of that customer: its plan, limits and counts |
| `PUT /api/v1/platform/organisations/{slug}/plan` | `{"plan"?:PlanKey,"limits"?:{Meter:int\|null}}` | operator, login under 5 minutes old: `BillingView`. See [Plans and usage](#plans-and-usage) |
| `GET /api/v1/platform/activity?before=` | | operator: `{"entries":[{"seq","at","actor","action","organisation"}],"next"}`: what was done to the organisations as such |

`Customer = {"slug","name","created_at","suspended":bool,"closed_at":str|null,"people":int|null}`.

`SessionView = {"required","authenticated","role":Role|null,"name":str|null,"organisation":{"slug","name"}|null,"operator":bool,"company":bool,"next","setup",
"seconds_left","idle_seconds_left"}`:

- `next` is what this person does first: `"code"` (not authenticated yet), `"change_password"` or `"set_up_two_step"`. While it is
  one of the last two, `role` is null and every call but `/session` and `/account` gets 403 `step_required`.
- `setup` is `"open"` when there is no user yet and the caller may make the first admin with `POST /users`, and `"closed"` when nobody
  can get in from there until someone sets up a login on the server.
- `seconds_left` is the time until the session ends, and `idle_seconds_left` until it ends if nobody uses it before then.

`Role = "viewer"|"trader"|"admin"`,
`User = {"name","role","created_at","disabled","must_change_password","two_step","last_login_at","sessions","email":str|null}`. Each role may also do what
the ones before it may, and a role that is too low gets 403 `forbidden`:

- **viewer** reads: every GET but `/users`, `/billing`, `/integrations`, `/admin/...` and `/platform/...`, and `POST /tools/{name}` for the tools in `VIEWER_TOOLS` (`harness_api/auth/roles.py`).
- **trader** also writes: orders, drafts, stopping trading, chat, every other tool and backtests. A new tool needs a trader until it is
  added to that list, which holds none that changes or starts something or costs model money. Scripts with the token are traders.
- **admin** also changes limits, sets trading back to `ACTIVE`, manages users, chooses the plan and sees what the AI costs, all of their own organisation.

A route that writes must be on a line of `harness_api/auth/permissions.py`, which is what the Roles screen shows. A test compares the two.

Who is who:

- With a name it is a user. The first one is made on the setup screen, or with `python -m harness_api.auth create-admin`, which asks for
  the password. There is always at least one admin who can sign in: a change that would leave none is a 409.
- Without a name it is the owner, an admin, with the password in `HARNESS_PASSWORD`. That password can't be changed in the app and has
  no second step, so keep it for emergencies once there are users.
- A caller on this machine is an admin while there is no password, no token and no user.

Organisations keep customers apart on one installation. Every installation starts with one, `default`, and most never have another:

- `organisation` in the sign-in is the end of the organisation's sign-in address, `/o/<slug>`. Without it, it is the first one. An
  unknown one gets the same 401 as a wrong password; a suspended one gets 403 `account_off`, after the right password only.
- A user belongs to one organisation, and names are only taken within it. Whose data a call works with comes from the session and
  from nothing in the request. Another organisation's id, name or key gets the 404 of one that doesn't exist.
- The last admin, the user list and `LOGIN_ATTEMPTS_TOTAL` count within an organisation.
- The nameless login, the token and this machine without a login belong to the first organisation.
- `operator` says that this person runs the platform. It gives no access to any other organisation's data.
- The browser keeps alerts, drawings and settings under `<key>@<organisation>/<name>`, so the next person at a computer doesn't get them.
- Background work (a backtest, a research run) runs as the organisation that asked for it. How many may wait counts within it.
- On PostgreSQL row security refuses another organisation's rows as well. The app must not sign in as a superuser, which skips it.
- The web app builds the link as `/join#<secret>`. A browser sends nothing after the `#`, and the app keeps only a hash. A link works
  once and for 72 hours, and wrong secrets count as sign-in tries.
- An operator is whoever signs in with `HARNESS_PASSWORD`, this machine without a login, and a user of the first organisation that
  `python -m harness_api.auth make-operator` named, who must use an authenticator app. Being an admin is not enough, and other
  organisations have none. An operator learns how many people an organisation has, and nothing else about it.
- A second organisation is refused with 409 unless `MORE_ORGANISATIONS=true`, the database is PostgreSQL, the app's own login there
  is no superuser and every customer's table has row security. With several, the app doesn't start when one of the last three fails.
- `python -m harness_api.customer_file` on the server takes one customer out into a file, deletes a closed one and brings one back.
  Nothing deletes a customer by itself. The rows in the activity log stay, since its chain runs through all of them.
- Chat messages and backtests a minute are counted for each person. The next backtest or research run is that of the organisation with
  the fewest running.
- In code: every table is a `Tenant` or in `SHARED` (`harness_api/tenancy.py`), which adds the filter to every query.

E-mail and company sign-in, both off unless the server's settings turn them on:

- An address belongs to one user of an organisation. Only an admin sets it, or an invitation that had it, because whoever reads its
  mail can choose a new password. A change ends the links that were sent before, and the old address is told.
- With `SMTP_HOST`, links go by e-mail and are shown to nobody. When one can't be sent, `mail_failed` is true and the secret is shown.
  A new link to an address ends the earlier one.
  An organisation may make 100 links an hour. Addresses are in no log and not in the activity log.
- A link for a forgotten password works for one hour, and three are sent an hour. None goes to an account that is off, or to an operator.
  Asking counts apart from the sign-in tries, with the same limits.
- A sign-in from an address and browser where the person has no session is told to them by e-mail, and so is a new password by link.
- Links in e-mails start with `PUBLIC_URL`, never with anything from a request.
- `CompanyLogin = {"issuer","client_id","has_secret":bool,"label","domains":[str],"new_role","enabled","changed_at"}`. The secret is kept
  encrypted and never comes back.
- It is OpenID Connect: the authorization code flow with PKCE. The provider returns to `/o/<slug>/company`, a page of the web app, which
  sends `code`, `state` and `iss` on with `POST /session/company/finish`. An answer works once, for ten minutes, in the browser that
  asked. Signature (RSA or EC keys of the provider only), issuer, audience, `azp`, nonce, times and `auth_time` are checked.
- Whom it signs in: whoever came with that `sub` before, else the user with that address if the provider says it is checked
  (`email_verified`, or `xms_edov` of Microsoft Entra) and `domains` has it, else, with `new_role`, a new viewer or trader. `new_role`
  needs `domains` and is never an admin. An operator can't sign in this way.
- It stands in for the password alone: two-step sign-in is still asked for, and passwords keep working. It counts as a recent login from
  `auth_time` on, and never when the provider doesn't send that.
- The provider's addresses must be `https` on port 443 and on the public internet. Each is looked up once and checked, and redirects and
  proxies from the environment aren't used.

Passwords and codes:

- A password has 12 characters or more, and the most common patterns are refused. One that somebody else chose is temporary: it only
  opens the change to one of your own, and runs out after 7 days.
- Tries count for 15 minutes, right ones aside: 5 from one address (`LOGIN_ATTEMPTS_PER_CLIENT`), 10 for one name from everywhere
  (`LOGIN_ATTEMPTS_PER_NAME`, whether or not the name exists) and 100 in all (`LOGIN_ATTEMPTS_TOTAL`). Wrong codes count too.
- `TWO_STEP_REQUIRED` (`nobody`, `admins` or `everyone`) says who must use an authenticator app. A code works once.
- A session ends `SESSION_IDLE_MINUTES` (60) after the last use and `SESSION_HOURS` (12) after the sign-in. A call with the header
  `X-User-Idle` is not use: the web app sends it while nobody touches the screen.
- With no admin who can get in, `python -m harness_api.auth reset` on the server gives someone a temporary password.

Chats, backtests, order drafts and research runs belong to whoever made them:

- You list, read, continue, confirm, dismiss and stop only your own. Someone else's id gets the same 404 as one that
  doesn't exist (from a tool, the same 400). This holds for an admin too.
- There are three kinds of owner: a user, by an id that a new user of the same name doesn't get; the app's owner, who is
  the nameless login or this machine without a login; and the token, one owner for all scripts.
- What was made before owners were recorded is the app's owner's. Without `HARNESS_PASSWORD` nobody sees it once there are users.
- Trading is shared within an organisation: everyone there sees its one paper account, its orders and the audit log. That ends when an
  admin gives each trader an account of their own: see [Whose paper account](#whose-paper-account).

- `HARNESS_PASSWORD` (12 characters or more) turns login on. Scripts use `Authorization: Bearer <HARNESS_API_TOKEN>`.
- With neither set and no users, only this machine can use the API.
- The cookie is `Secure` on every host but localhost, so a browser on a plain http address drops it. After a 204, ask
  `GET /session`: `authenticated` false means that the browser didn't keep the cookie.
- An open stream (`/analysis/stream`, `/market/stream`, `/chat`) ends within about 5 seconds of a sign-out, the end of the session or the
  loss of the role. It doesn't count as use of the session.
- `X-Forwarded-For` counts only from the host in `TRUSTED_PROXY`, which is the web container in Docker.
- In Docker, nginx also answers by itself in the same error shape: 429 `too_many_requests` over
  `WEB_REQUESTS_PER_SECOND` from one address, 413 for a body over 1 MB, and 503 `unavailable` while the API starts.
- With a cookie, every POST, PATCH and DELETE needs an `Origin` that is the app's own or listed in `CORS_ORIGINS`; otherwise 403.
  So does every WebSocket handshake, with or without a cookie, unless it brings the token. `/market/stream` refuses a foreign
  `Origin` with 403 too, but works without one, because a browser sends none when a page reads from its own site.
- Changing limits, users or integrations, and allowing more trading, need a person whose login is under 5 minutes old
  (403 `fresh_login_required`). Tokens can't.

## Platform health

For an operator only. Its jobs and events are those of every customer. A retry and a cancel need a recent sign-in and are in the audit log as `job.retry` and `job.cancel`, in the same
transaction. The payload of a job or an event is never sent. Shapes: `harness_api/platform_health.py`.
`Level = "ok"|"warning"|"down"|"not_configured"`.

| Endpoint | Result |
|---|---|
| `GET /api/v1/platform/health` | `{"at","parts":[{"name","level","detail"}],"processes":[{"process","level","instances","heard_at"}]}`. A process is `ok` when it was heard from in the last minute |
| `GET /api/v1/platform/jobs?status&kind&offset&limit` | `{"jobs":[JobView],"total","counts","kinds"}`, the last changed first |
| `POST /api/v1/platform/jobs/{key}/retry` | `JobView`. A failed or cancelled job starts from the beginning. 409 for any other |
| `POST /api/v1/platform/jobs/{key}/cancel` | `JobView`. 409 when it has ended |
| `GET /api/v1/platform/events?waiting&limit` | `{"relay","detail","waiting","lag_seconds","events":[EventView]}` |
| `GET /api/v1/platform/backups` | `{"level","detail","archiving","last_archived_at","last_failed_at","failed_count","runs":[BackupRun]}`. `infra/backup/take.sh` writes a run when it has finished |

## Integrations

An integration is an open source project or an outside service that an operator turns on and off for every customer while the app runs. Each is one file in
`apps/api/src/harness_api/integrations/catalogue/`.

| Method and path | Returns |
|---|---|
| `GET /api/v1/integrations/summary` | `{"integrations":[{"id","title","on":bool,"state":State}]}`, for every role. `on` is whether its screens and tools work now |
| `GET /api/v1/integrations` | `{"integrations":[Integration]}`, for an operator |
| `PATCH /api/v1/integrations/{id}` body `{"revision":int,"enabled"?:bool,"settings"?:{}}` | `Integration`. `settings` has only the fields to change. 409 `conflict` when `revision` isn't the newest, 422 when a setting doesn't fit |
| `POST /api/v1/integrations/{id}/test` body `{"settings"?:{}}` | `{"ok":bool,"health":Health,"detail"}`: asks the service, with these settings if there are any. Nothing is saved. `ok` is true for `ok`, and for `degraded` while it shows a sample: it can be turned on. With a value missing in `.env` it is `not_configured`, and `detail` names it |

```jsonc
// State = "off" | "needs_setup" | "starting" | "live" | "degraded" | "error". The operator picks on or off; the app works out the rest.
// Integration
{"id":"worldmonitor","title","summary","category","licence","setup":"what to do on the server first","adds":["what stops when it is off"],
 "enabled":true,"state":State,"detail","checked_at":"ISO"|null,"revision":3,
 "settings":{"cache_seconds":60},"settings_schema":{/* JSON Schema of settings */},
 "env":[{"name":"WORLDMONITOR_API_KEY","label","required":false,"set":true}],
 "processes":[{"process":"api|worker|market","state":State,"detail","checked_at"}],"updated_by":str|null,"updated_at":"ISO"|null}
```

- The last three routes need an operator at the screen, and the last two a recent sign-in. A token and the chat can't call them. Each change is in the audit
  log as `integration.on`, `integration.off` or `integration.settings`, in the same transaction.
- Keys and addresses stay in `.env`. `env` says only whether each is set.
- Every process takes a change over within 15 seconds, or at once with PostgreSQL. It is `live` only when each process it needs has the
  newest revision and says that it works.
- Until an operator first uses the switch, what `.env` sets up is on: WorldMonitor with `WORLDMONITOR_URL`, AI chat with
  `GEMINI_API_KEY`, and the NSE and BSE prices named in
  `DAILY_PRICES`. `MARKET_PROVIDER=bhavcopy` turns the NSE prices on too, unless `MARKET_SYNC` is false. LightGBM, AI research and live analysis are on too, because
  what they do is older than their switches. Everything else is off.
- OpenBB and WorldMonitor need an address. Without one, and while the app's prices are made up too, they show made-up figures instead of
  `needs_setup`: `degraded`, with `synthetic:true` in what they send. Nothing of it is stored, and beside real prices there is no sample.
- While it is off, its tools are in neither `/tools` nor the chat, its jobs don't run, and its own routes answer 409 `integration_off`.
  `/intelligence/events` is older than this and stays 200 with what is stored.

## Data and closing an account

Both exports are ZIP files of JSON lists with a `README.txt`. They are POSTs, because each one goes to the activity log
(`account.export`, `data.export`). One is made at a time for each
organisation; another gets 429.

- No file holds a password hash, an authenticator secret, a recovery code or a session key.
- Your own: login, sessions, watchlist, workspace, layouts, chats, backtests, factor tests, research, order drafts, your own paper account if you
  have one, and what the activity log says about you.
- The organisation, for its admin: users, every paper account with whose it is, its activity log with every hash and its newest entry, forecasts, models, news and
  alerts. Chats, backtests, research and drafts are private to whoever made them, so for them it only has counts. Prices are left out.
  It is a copy to read, and can't be loaded back.
- Closing deletes the login, sessions, watchlist, workspace, layouts, chats, backtests, factor tests, research and drafts at once. Paper orders and alerts
  stay, because they are the organisation's record (a paper account of your own is closed),
  and so do the costs of AI calls, because the month's cap of the organisation counts them. **The activity log is not touched**: it gets one more entry, `account.close`, and `verify` still passes.
- When an admin removes a user, their chats, backtests, research and drafts stay in the database and nobody can open them.

Both hold only the caller's organisation, and the public news, models and forecasts. `tenancy` picks the rows, as for every other query.

## Plans and usage

For an admin, about their own organisation: each has a plan and counts of its own. No price is set and nothing is ever charged: `price` is null until the owner of the product chooses one, and the
screen says "Price not set". No call takes a card.

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/v1/billing` | | `BillingView` |
| `POST /api/v1/billing/plan` | `{"plan":"team"}` | `BillingView`. Needs a login under 5 minutes old. 409 `conflict` when it can't be chosen, is the one in force, or has fewer seats or alerts than are in use |

```jsonc
// BillingView {"plan":Plan,"status":"active|trial|trial_ended","trial_ends_at":"ISO"|null,"month":"2026-12-01","resets_on":"2027-01-01",
//   "usage":[{"meter":Meter,"used":int|null,"limit":int|null,"own_limit":bool,"monthly":bool}],"plans":[Plan],"provider":{"name","sample":bool}|null}
// Plan {"key":"unlimited|trial|team|business","name","about","limits":{Meter:int|null},"price":null,"trial_days":int|null}
// Meter = "seats|alerts|assistant_messages|research_runs|backtests|ai_cost". A null `limit` is no limit.
```

- `BILLING_PROVIDER` is `none` by default: the plan is `unlimited`, `plans` is empty, `provider` is null and nothing is refused, but for
  limits that an operator set.
  With `sample` a customer without a plan starts a trial, and a chosen plan counts at once. A real provider is another class behind
  `harness_api/billing/provider.py`. While it still has to confirm a change, the answer to the call above has the old plan.
- What goes past the plan is 403 `plan_limit` with a sentence that says what is used up and what to do. In a chat it is the error of
  the tool. After the end of a trial, everything that is counted is refused so. The rest goes on: reading, paper orders, stops.
- `seats` are the accounts that are turned on; the login without a name takes none. `alerts` are those that are active on the server,
  not those a browser keeps when there are no live prices; it is null when this process has no alerts.
- `ai_cost` is what the AI model cost this month, in millionths of a US dollar, for the chat and for research. Every call to the model is
  charged the most it can cost before it is made, and the real cost after, at `AI_INPUT_USD_PER_MILLION` and `AI_OUTPUT_USD_PER_MILLION`.
  A call that doesn't fit is not made: the chat answers 403 `plan_limit`, or ends with an `error` event in the middle of an answer, and a
  research run goes on without the model. Commands go on. A call that was cut off stays counted in full.
- An operator can set the plan of a customer, and limits of its own that win over the plan's (`own_limit`). `limits` replaces all that were
  set: null is no limit, one that is left out is the plan's, and `{}` takes them all away. Nothing that is there goes. The change is in the
  platform's activity and in the customer's own log. Without plans on this server, `plan` is 409 and `limits` still work.
- The other three count from the first of the month in India, for everyone in the organisation together. A message counts when it is sent, commands and
  retries too, and deleting a chat gives nothing back. A backtest that was done before, a request for research that is already
  waiting and work that doesn't start are not counted.

## Your brokers and your own assistant

A person connects their own broker to see what they hold. It reads only: no address here places, changes or cancels
an order. The only brokers are practice ones inside the app (`practice` for India, `practice-global`,
`practice-currency`), so no real account is reached. A connection is its owner's alone, also inside an organisation.
So it ends when somebody else sets its owner's password or resets their two-step sign-in, and when a password is chosen by a link.

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/v1/brokers` | | `Brokers = {"brokers":[{"id","title","sample":bool,"markets":[str],"currencies":[str],"notice","state":"not_connected\|waiting\|connected\|login_needed","account_label":str\|null,"connected_at","expires_at"}]}` |
| `POST /api/v1/brokers/{broker}/connect` | | `{"state","login_url":str\|null}`. Trader, a person, signed in a few minutes ago. With no `login_url` the app shows the login itself and the code is `practice` |
| `POST /api/v1/brokers/{broker}/callback` | `{"state","code"}` | `Brokers`; 409 when `state` ran out (10 minutes) or was used |
| `DELETE /api/v1/brokers/{broker}` | | `Brokers`; 404 when it isn't connected |
| `GET /api/v1/brokers/{broker}/portfolio` | | `{"holdings":[{"symbol","market","asset_type":"equity\|etf\|currency_future","currency","quantity","multiplier","average_price","last_price","value","profit"}],"cash":[{"currency","amount"}],"as_of"}`. Amounts are text and stay in their own currency. 409 when a login is needed: each day's ends at 06:00 India time |
| `GET /api/v1/mcp-keys` | | `Keys = {"path":"/api/v1/mcp","keys":[{"id","name","created_at","expires_at","last_used_at"}]}` |
| `POST /api/v1/mcp-keys` | `{"name"}` | 201, one key with `"key"` and `"path"`; the key is shown this once. Fresh login. At most 10, each for 90 days. A password change, signing out everywhere else, turning two-step sign-in on, a forced sign-out or turning the account off removes them |
| `DELETE /api/v1/mcp-keys/{id}` | | `Keys` |
| `POST /api/v1/mcp` | MCP (JSON-RPC, streamable HTTP, stateless) | Opens with `Authorization: Bearer <key>` and nothing else. Offers the tools that only read, `get_broker_holdings` among them, as its maker. At most 60 tool calls a minute |

## Goals: reports that the assistant writes by itself

A goal is a saved wish such as "Each evening, check my watchlist and my brokers and tell me what changed", with a time in
India, daily or on chosen weekdays, and a last day. The worker runs it as its owner and saves a report. A goal is its owner's
alone, also inside an organisation.

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/v1/goals` | | `Goals = {"goals":[{"id","text","at":"18:00","weekdays":[0-6],"ends_on":date,"created_at","state":"active\|paused\|ended","next_run_at":datetime\|null,"newest_run":GoalRun\|null}],"most_active":5}`. `weekdays` 0 is Monday, and an empty list is every day |
| `POST /api/v1/goals` | `{"text","at","weekdays","ends_on"}` | 201 `Goals`; 409 with 5 active ones; 422 for a slash command or a last day more than 90 days ahead |
| `PUT /api/v1/goals/{id}` | as `POST` | `Goals`. Changes it in place and keeps its reports; a new time never runs for one that has passed. 409 when an ended one has no room to start again |
| `PATCH /api/v1/goals/{id}` | `{"paused":bool}` | `Goals`; 409 when there is no room for it, or it has ended |
| `DELETE /api/v1/goals/{id}` | | `Goals`. Its reports go too |
| `POST /api/v1/goals/{id}/runs` | | 202 `GoalRuns`: one more run now, as `waiting`. 409 while one waits or runs, or when the goal has ended. Counts as a chat message for the rate limit |
| `GET /api/v1/goals/{id}/runs` | | `GoalRuns = {"runs":[GoalRun]}`, the newest 100. `GoalRun = {"id","scheduled":bool,"status":"waiting\|running\|done\|failed","error":str\|null,"created_at","finished_at"}` |
| `GET /api/v1/goals/{id}/runs/{run_id}` | | `GoalRun` with `"report"` (Markdown) and `"tool_calls"`, which are as in a chat message |

- Reading needs a viewer. The rest needs a trader who is a person: a script, the chat and a goal can't do it.
- **A run only reads.** It has the rights of a viewer, and never counts as a person at the screen. It may use the tools a
  viewer may, `get_broker_holdings` among them, and `propose_alert` and `propose_watchlist_change`, which change nothing
  until a person presses the card in the report. The two also need the goal's own words to be about them. Everything else
  is refused in code, whatever the model asks for: orders, drafts, stops, limits, backtests and research. Slash commands do
  nothing.
- A goal runs at most once a day by the clock. A worker that was off runs what it missed in the last 6 hours, and no more.
- With no AI model the report is a fixed summary of the market, the watchlist, the brokers and the paper account.
- Each run counts as an assistant message of the plan, and its AI cost counts in the month's budget. `CHAT_TOTAL_TIMEOUT_SECONDS`
  is its time limit. A failed run says why in `error`. One that is not done after an hour counts as failed.
- Nothing runs for someone who was turned off, who is no trader any more or who still has to finish their sign-in, nor in an
  organisation that is suspended or closed. Removing a person removes their goals and reports.
- The activity log has `goal.create`, `goal.change`, `goal.delete`, `goal.run_now` and `goal.run`, without the words of the goal.
- The worker is needed: without `python -m harness_api.worker`, a run stays `waiting`.

## Daily leads

A lead is one stock worth looking at after a session, with reasons and what speaks against it. It is not an order or
advice. The worker saves one list for each session and it is never changed. Sample and real lists are kept apart, and
these routes answer with the kind that `MARKET_PROVIDER` shows.

| Method and path | Answer |
|---|---|
| `GET /api/v1/leads?day=YYYY-MM-DD` | `Leads = {"day":date\|null,"synthetic":bool,"recorded_at":datetime\|null,"unlisted_day":date\|null,"leads":[Lead],"issues":[str]}`. Without `day`, the newest list. `day` is null when nothing is saved. An empty `leads` with a `day` means that the rules found nothing that day. `unlisted_day`, only without `day`, is a newer session that has prices and no list |
| `GET /api/v1/leads/record?limit=100&offset=0` | `{"synthetic":bool,"needed":100,"totals":[LeadTotal],"rows":[LeadRecordRow],"count":int,"evenings":LeadEvenings}`, newest first. `totals` is over all leads, `rows` is one page |

- `Lead = {"instrument_id","symbol","name","rank":1-10,"rules":[str],"reasons":[str],"against":[str],"close":str,"invalid_below":str,"sources":[{"title","url":str\|null}]}`. `close` is the close of `day`. A source's title is untrusted text.
- `LeadRecordRow = {"day","instrument_id","symbol","name","rank","rules","close","invalid_below","broken":bool\|null,"results":[{"horizon","status":"open\|done\|no_result","ended_on","return_pct","average_pct"}]}`
- `LeadTotal = {"horizon","finished","open","without_result","beat_average","mean_return_pct","mean_average_pct","enough":bool}`
- `LeadEvenings = {"saved":int,"expected":int,"missing":[date]}`, over every trading day of the exchange calendar since the first saved list, so holidays are never missed. A day is missed once the next session has opened without its list, and no list is made for it afterwards. `expected` is `saved` and the missed days. `missing` is newest first.
- Both need a viewer. Nothing over HTTP writes a list.

The rule behind a lead can be tested on past prices. The worker does it, one at a time. The same rule, prices and version of
the app are tested once, for everyone.

| Method and path | Answer |
|---|---|
| `POST /api/v1/leads/rule-tests` | Body `{"rule":"breakout\|announcement"}`. `LeadRuleTest`, with 202, or 200 when it was done before. Asking again for a failed one starts it again. Needs a trader. 400 `tool_error` when the rule needs announcements and none are loaded. Counts in the backtests per minute, not in the plan |
| `GET /api/v1/leads/rule-tests/{test_id}` | `LeadRuleTest`. Read it every few seconds until `state` is `done` or `failed`. Needs a viewer |

- `LeadRuleTest = {"id","rule","state":"queued\|running\|done\|failed","synthetic":bool,"error":str\|null,"report":LeadRuleReport\|null}`
- `LeadRuleReport = {"source","synthetic":bool,"data_version","first":date,"last":date,"days","quiet_days","stocks","charges":str,"needed":100,"results":[LeadRuleResult],"cautions":[str]}`. The rule was asked on `days` sessions from `first` to `last`, for at most ten leads each, and found none on `quiet_days`. `charges` says in words what was taken off. With `synthetic`, the result proves nothing.
- `LeadRuleResult = {"horizon","leads","lead_days","open","without_result","stopped","gained_pct","beat_average_pct","before_charges_pct","mean_return_pct","mean_average_pct","difference_pct","error_pct","worst_run":{"first","last","days","difference_pct"}\|null}`. `leads` are the finished ones. The figures are percent, after charges except `before_charges_pct`, and null when no lead has finished.

### The evening brief: the top leads, researched

Once for each session, the worker researches the first `IDEA_DESK_STOCKS` leads (not set: 3, or 0 where plans are sold; 0 turns it off) for each organisation that is
not suspended, and saves one ranked brief. It never drafts or places an order.

| Method and path | Returns |
|---|---|
| `GET /api/v1/ideas?day=YYYY-MM-DD` | `{"synthetic":bool,"stocks":int,"brief":IdeaBrief\|null,"waiting_day":date\|null}`. Without `day`, the newest brief. `stocks` is the setting. `waiting_day`, only without `day`, is a newer list of leads that has no brief, or not yet. Needs a viewer |

- `IdeaBrief = {"day":date,"synthetic":bool,"made_at":datetime,"analysed":bool,"ideas":[Idea]}`. Without an AI model `analysed` is false, and the facts are listed and not weighed. A day without leads has a brief without ideas.
- `Idea = {"rank","lead_rank","instrument_id","symbol","name","close":str,"invalid_below":str,"reasons":[str],"against":[str],"why_not":str\|null,"proven_for":int,"proven_against":int,"speaks_for":[IdeaPoint],"speaks_against":[IdeaPoint],"facts":[IdeaPoint],"unknown":[str],"notes":[str],"synthetic":bool}`. `reasons` and `against` are those of the lead. `why_not` says why a stock was not researched.
- `IdeaPoint = {"text","opinion":bool,"synthetic":bool,"sources":[{"title","url":str\|null}]}`. A model that had read the web may have written the text: show it as plain text. `synthetic` marks what rests on made-up samples.
- Fixed rules make the order: researched stocks first, then how many more proven points speak for a stock than against it, then the order of the leads.
- The runs are ordinary research runs under the switch `ai_research`. They count in the plan's research runs, in the organisation's AI budget, and in the caps of a person called "Idea desk". What can't be started is in the brief with the reason.
- The brief is saved when all runs have ended, or after two hours or at the next open with what there is.

### The evening's leads by e-mail

Off until a person turns it on for themselves. It goes to the e-mail address of their own account and nowhere else.

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/v1/lead-messages` | | `LeadMessages = {"on":bool,"when_empty":bool,"available":bool,"email":str\|null,"last":{"day":date,"sent":bool}\|null}`, about the caller alone. `available` is false without a mail server (`SMTP_HOST`) or without an address |
| `PUT /api/v1/lead-messages` | `{"on":bool,"when_empty":bool}` | `LeadMessages`. `when_empty` asks for a message on a day without a lead too. 409 to turn it on without a mail server, an address or an account of one's own |

- Reading needs a viewer. Changing it needs a trader who is a person, not a script.
- At most one for each person and day. It is sent within a minute or so after the list is saved, by the API and not the worker.
- Quiet hours start at 22:00 IST: a list that is saved later, or on a later day, is not mailed. It is in the app.
- The day is marked before the mail leaves, so a message that fails is not tried again. `last.sent` is then false.
- Sample leads say so in the subject and in the first words.
- Nothing goes to someone who was turned off, who is no trader any more or who still has to finish their sign-in, nor in an
  organisation that is suspended or closed. Removing a person removes their choice.
- The activity log has `lead_messages.change`, without the address.

## Assistant settings

What a person wants of the assistant. Theirs alone, also inside an organisation. Scheduled goal runs follow
the instructions and the saved facts too, before the rules of a goal, which win. They leave the limits aside, and do not
use a tool that is switched off.

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/v1/assistant/settings` | | `Settings = {"instructions":str,"max_steps":int\|null,"max_tokens":int\|null,"most_steps":int,"most_tokens":int,"model":str\|null}`. A null limit is the server's own, `most_steps` or `most_tokens`. `model` is null with no AI model |
| `PUT /api/v1/assistant/settings` | `{"instructions","max_steps","max_tokens"}` | `Settings`. 403 for a viewer or anyone who is not a person who logged in; 422 for more than 4000 characters or a limit above the server's |
| `GET /api/v1/assistant/tools` | | `{"tools":[{"name","description","effect":"read\|simulate\|act\|admin","on":bool}]}` |
| `PUT /api/v1/assistant/tools/{name}` | `{"on":bool}` | The same list. 403 as above; 404 for a name that is no tool |
| `GET /api/v1/assistant/skills` | | `Skills = {"skills":[{"id","name","description","body","updated_at"}],"most":20}`, by name |
| `POST /api/v1/assistant/skills` | `{"name","description","body"}` | `Skills`. 403 as above; 409 `conflict` for a name already used or a 21st skill; 422 for a name over 60 characters or a description over 200 (each one line), or a body over 4000 |
| `PUT /api/v1/assistant/skills/{skill_id}` | `{"name","description","body"}` | `Skills`. As above; 404 for a skill that isn't yours |
| `DELETE /api/v1/assistant/skills/{skill_id}` | | `Skills`. 404 for a skill that isn't yours |
| `GET /api/v1/assistant/memory` | | `Memory = {"facts":[{"id","fact","created_at"}],"most":50}`, oldest first |
| `POST /api/v1/assistant/memory` | `{"fact"}` | `Memory`. A fact already kept stays as it is. 403 as above; 409 `conflict` for a 51st; 422 for more than 300 characters or more than one line |
| `DELETE /api/v1/assistant/memory/{fact_id}` | | `Memory`. 404 for a fact that isn't yours |

- A tool that is off is not offered to the model and is refused, in the person's chats and in their goal runs.
- The instructions go to the model after the built-in rules, marked as the person's own. They never count as asking for
  an order, an alert or a change: the gate reads only the message.
- A skill is a note in Markdown. In chats, not in scheduled runs, the model sees each name and description and opens one
  with the tool `load_skill`, which is only offered to someone who has a skill and hasn't switched it off. A skill's
  words never count as asking for an order, an alert or a change.
- The activity log has `assistant.skill` with `add`, `edit` or `delete`, never a name or a word of it. A data export has
  `skills.json`, and removing a person removes their skills.
- The chat tool `propose_schedule {text, at, weekdays}` only suggests a schedule: its result data is
  `{"proposal":{"kind":"schedule","text","at","weekdays"}}`, and the person's press on the card calls
  `POST /api/v1/goals`. It needs the person's own words to ask for something regular, needs a trader, and a
  scheduled run can't use it.
- The chat tool `propose_memory` only suggests a fact: its result data is `{"proposal":{"kind":"memory","fact"}}`, the
  web app shows a card, and only the person's press saves it. It needs the person's own message to ask, or to say
  something about themselves ("remember", "I prefer"). Saved facts go to the model in chats and in scheduled goal runs, and
  never count as asking for an order, an alert or a change. The log has `assistant.memory` with `save` or `delete`,
  never the fact. A data export has `memory.json`, and removing a person removes their facts.
- The model itself can't be chosen: the server has one, and AI cost is counted at its prices.
- The activity log has `assistant.settings` with the limits, never the words. A data export has `assistant.json`, and
  removing a person removes their settings.

## Orders from chat: a draft, then a person confirms

The chat tool is `draft_paper_order`. It checks the order and changes nothing. Its result data is
`{"draft":{"id","ticket":OrderTicket,"estimated_value","estimated_charges","draft_hash","expires_at"}}`,
and `"currency"` too when that isn't `INR`. The UI
shows a card with Confirm and Dismiss. No tool can confirm.

`POST /api/v1/paper/drafts/{id}/confirm` with `{"draft_hash":str}` places the order once and returns `OrderView`;
confirming again returns the same order. `draft_hash` is the one from the draft that the person saw. It covers the
account, symbol, side, quantity, order type and prices.

- Only a person can confirm: a login with trader rights, or this machine while no login is set up. The token gets 403.
- 409 `draft_changed` when the saved order is not the one that was shown. This press placed nothing.
- 404 unknown or someone else's, 410 `draft_expired` (after 5 minutes, `DRAFT_MINUTES`) or `draft_dismissed`, 422 without a `draft_hash`.
- The risk limits are checked again. A refused order comes back with status `REJECTED` and its `reason`.

`GET /api/v1/paper/drafts` lists the caller's own drafts that are not confirmed, dismissed or expired, newest first, for the
Assistant's Approvals page. Each is the `draft` object above, ready for the same Confirm and Dismiss. `synthetic` is true when
the prices behind the estimates are sample data. Nobody sees another person's drafts, an admin neither.

A `client_order_id` of your own can't start with `draft-`. `POST /api/v1/paper/orders` stays for the order ticket, where the press is the confirmation.

## Core process (internal, port 8001)

`python -m harness_api.core`, one process for all paper accounts of all organisations, on PostgreSQL only. It holds a row in
`account_leases` for each account and fences every write with its token. A second one waits.

Each account has its own queue and recovery. An order goes to the account of whoever sent it: the API says who that is, from the
session, and the tables `company_paper` and `trader_accounts` say which account they trade in. A new account opens within a few seconds
(a hundred at once in about ten), and until then, or while the organisation is suspended, its commands get 503 `not_writer`.
`SetTradingState` and `SetLimits` are for every account of the sender's organisation, and the reply is about the sender's own. A stop
is saved for the organisation first, so it holds for an account that isn't open. `scripts/halt.sh` and the halt file stop the accounts
of all organisations, also one that opens later: see the [runbook](runbooks/kill-switch.md).
`/readyz` is 200 or 503 for the first account, so that no customer's account gets the process restarted. `accounts_not_ready`, and the
metric `core_accounts_not_ready`, count the others that take no orders or whose books differ.

With `CORE_URL` set, the API sends every change of the account there and saves none itself. Reads come from the
database and go on while `core` is stopped; writes then get 503 `core_unavailable`. Without `CORE_URL` the API writes the
account itself, so never run `core` beside such an API: that would be two writers.

```
GET  /healthz    200 while the process runs
GET  /readyz     200 when it owns the account and takes commands, else 503, with
                 {"ready", "state": "waiting" | "recovering" | "ready", "books", "limits_version", "accounts_not_ready"}
GET  /metrics    Prometheus text. `outbox_lag_seconds` is the age of the oldest event not yet published
POST /commands   Authorization: Bearer $CORE_SECRET
                 Idempotency-Key: <id>          required for PlaceOrder; a repeat returns the first order
                 {"command": {...}, "sender": {"kind", "role", "user", "session", "fresh", "conversation", "trace_id", "user_id"}}
```

| `command.type` | Fields | Reply |
|---|---|---|
| `PlaceOrder` | `ticket` (an `OrderTicket`) | `OrderView` |
| `ModifyOrder` | `order_id`, `quantity`, `price`, `trigger_price` (null: as it is) | `OrderView` |
| `CancelOrder` | `order_id` | `OrderView` |
| `SetTradingState` | `state`, `reason` | `AccountSnapshot`. Allowing more needs a person who just logged in, and `ACTIVE` an admin |
| `SetLimits` | `limits` (`RiskLimits`), `reason` | `RiskLimits`. Needs an admin who just logged in |
| `ResetAccount` | `starting_cash`, optional `starting_dollars`, `reason` | `AccountSnapshot`. Needs an admin who just logged in |
| `ConfirmDraft` | `draft_id`, `draft_hash` | `OrderView`. A second one returns the same order |
| `Refresh` | | `AccountSnapshot`. `core` sends it to itself every 5 seconds, to book what new prices fill |

Commands run one at a time, in the order they arrive. Errors use the API's shape; `not_writer`
(503) means this process doesn't own the account and nothing was changed. While PostgreSQL can't
be reached, every command gets 503 `unavailable`.

The account, the order's events, fills, ledger entries, positions and outgoing events are one
transaction. With `REDIS_URL`, `core` then publishes the events on the topic `orders`
(`docs/events/README.md`). While Redis is away they wait in the table `outbox`.

Each fill, ledger entry and position has its `currency`, `INR` for all from before there was one. An entry is in one
currency, so the ledger sums to zero for each currency alone. The first dollars of an account are an entry of the kind `GRANT`.

Every start checks the account first: cash and holdings are worked out again from the fills and
compared with what is stored, and every held stock needs a price within 30 seconds. If that passes,
trading goes on in its earlier state. If not, the account is `HALTED` with the reason,
`reconciliation_differences_total` rises by the number of differences, and each one is logged with
the expected and the stored value. Going back to `ACTIVE` is refused with 409 until the books agree.

An order that was on its way when `core` stopped is never sent again. It ends `REJECTED` with
`reason_code` `NOT_SENT`, or with the outcome that the execution adapter knows.

## The list of shares

Every share that NSE and BSE list, whether or not a price of it is stored. It is apart from
`/market/instruments`, which has only what has a price: rankings, backtests and forecasts read that.

```jsonc
// ListingSearch
{"results": [ListingView], "directory": ListingDirectory}
// ListingLookup: `invented` names the made-up demo companies that were asked for while prices are real
{"listings": [ListingView], "invented": ["ZELQORA"], "directory": ListingDirectory}
// ListingView: `has_prices` is true only for stored real prices
{"symbol": "BSE:INFY", "name": str, "exchange": "NSE"|"BSE"|"NYSE"|"NASDAQ", "isin": str|null, "scrip_code": str|null,
 "status": "listed"|"delisted", "has_prices": bool, "last_price_date": "2026-12-18"|null}
// ListingDirectory: `source` and `as_of` are null until a list was synced
{"source": str|null, "as_of": "2026-12-18"|null, "count": int, "synthetic": bool}
```

- A symbol is `INFY` on NSE and `BSE:INFY` on BSE. A BSE share whose ticker is missing, repeated or not
  allowed is `BSE:` and its scrip code.
- With made-up prices (`MARKET_PROVIDER=synthetic`) the list is the demo companies and nothing else, and
  the made-up US ones where the caller's organisation has them. Real lists have Indian shares only.
- Ranking: exact ticker, ISIN or scrip code; exact old ticker or common name; ticker prefix; name prefix;
  word prefix; ticker contains; name contains. NSE stands before BSE on a tie, and delisted shares last.
  `bse tcs` and `BSE:TCS` ask for one exchange.
- `python -m harness_api.listings sync` takes the list in, and so does the integration `stock_list` on
  weekdays at 07:30 IST. A share is `delisted` after it was missing from five good syncs on different days.
- `GET /market/bars/{symbol}` answers 404 `no_prices` for a listed share without a stored price, and
  `unknown_symbol` for one that is not listed. A paper order for such a share is refused.
- With no daily price stored at all, `/market/instruments` is an empty list and `meta.as_of` is null.
  Routes that need prices answer 400 `no_prices_loaded`. So do the bars until a list was synced, since
  nobody knows yet what is listed.
  The paper account and the kill switch still answer, so a fresh install can be stopped and `core` starts.
- Stored BSE prices are read by scrip code, through the list: `/market/bars/BSE:INFY` has them, and
  `/market/instruments` does not.
- `GET /market/bars/{symbol}?backup=true` is for the chart. For a listed share with no stored price it
  answers with Yahoo Finance's daily bars and a `label` to show, if the integration `yahoo_prices` is on
  and the caller is the owner at the screen. One share a request, cached for 15 minutes, never stored.
  `has_prices` stays false, and paper orders, rankings, backtests and forecasts never see these bars.

## `apps/web` (React, Vite, shadcn/ui; dev port 3100)

In development Vite proxies `/api` to `http://localhost:8000`. In production FastAPI serves the built files from the same origin.
The browser calls `/api/v1/*` with `credentials: "include"` and holds no secret.

## Factor lab

`FactorRun`: `{"id","factor","horizon","sector","years","stocks":int,"state":"queued"|"running"|"done"|"failed"|"canceled","error":str|null,
"created_at","updated_at","result":null|{"report":FactorICReport,"coverage":0..1,"days":[{"date","ic","average":float|null}]}}`. A
worker does the test, so it survives a restart of the API. Judge a factor by `t_stat_non_overlapping`: `t_stat` counts overlapping
returns as if each were new. `average` is over 60 sessions.

Screens with an address of their own: `/account/...`, `/start` (first steps), `/help` and `/help/<topic>`, `/status`, and
`/legal/risk`, `/legal/terms` and `/legal/privacy`, which open without a sign-in. The three notices are drafts for a lawyer:
what only the company can say stands in square brackets.

## Research agents (`packages/research`)

Tools: `plan_research {symbol, question}`, `start_research {symbol, question, depth?, researchers?}`, `get_research_report {run_id}`, `list_research_runs {limit}`,
`cancel_research {run_id}`, `get_stock_news {symbol, limit}`, `get_event_impacts {symbol?, limit}`. None touches the paper account.
`start_research` and `cancel_research` have the effect `act`. A run belongs to the person who started it. Chat allows them only on the person's own
plain command: one start for each stock it names ("research INFY", `/research INFY`), one cancel ("stop
the research", `/stop ID`). `/report ID` reads a run. A done report is
`{"run_id","status","symbol","claims":[{"text","sources","agent","side",
"confidence","opinion","note"}],"sources":[{"id","title","quote","url","as_of","available_at","content_sha256",
"provider","synthetic"}],"removed","warnings","synthetic",
"usage","model","prompts","unknown","points_to_weigh"}`. `side` is `for`, `against` or `neutral` and
`confidence` is `high`, `medium` or `low`; claims stored before they were kept read `neutral` and `low`. Show
the claims against the stock beside those for it, and end with `points_to_weigh`, a list of plain sentences. A
report holds no advice, price target or odds. `as_of` is the publisher's own time and `available_at` is when
this app first had the source. `title` and `quote` are untrusted web text. `quote` is `""` and
`content_sha256` is null in reports stored before they were kept. A `filing-N` source is a company announcement:
it shows what the company told the exchange, not that it is true. `strategy-1` is a quick backtest, which counts
against the plan's backtests, and `forecast-N` a saved forecast for N sessions. In `forecast-unproven-N` the model
is not proven or the forecast was made late, and each claim that cites it is a `neutral` opinion with low confidence.
A claim whose sources are all `news-N` is a related headline that nobody checked: it is always `neutral`, never one of
`points_to_weigh`, and the app lists it apart from the findings. Only news of the company, its sector or a rule about
the stock is used, not news about the whole market. A run is `queued`, `running`, `done`, `failed` or `cancelled`.

`plan_research` starts nothing and needs no key. It gives `{"plan":{"symbol","question","steps":[{"name",
"title","does","sources":[str],"optional"}],"reviewer","gaps":[str],"cost"}}`, shown as a card. The person ticks
who runs and presses Start, which calls `start_research` with `researchers`. The names are `price`, `market`,
`company`, `news`, `risk`, `strategy` and `forecast`. `price`, `risk` and the reviewer always run, and whoever
else is not in the list is left out, which the report's `warnings` then say. Without `researchers`, as when they
type "research INFY", all run at once.

`depth` is `standard` (the default) or `committee`, which the chat starts only when the person's message says
"committee". A committee run adds a debate and a risk review after the reviewer, and its report has
`"debate":{"points":[{"id","side","round","text","claims":[places in claims, from 1],"sources","answers":id|null}],
"risks","unsettled","invalidation":[{"text","claims","sources"}],"balance":"leans_for"|"leans_against"|"mixed"|
"too_little"|null,"sources",...}`, or `null` when the debate broke off, which `warnings` then says. `balance` weighs the evidence and
is never advice.

Three switches rule the AI: `ai_chat`, `ai_research` and `research_committee` (which needs `ai_research` too). Off means: the chat
takes commands only, `start_research` is refused, a run under way ends as `cancelled` with the reason, and finished reports stay
readable. `ai_chat` is on by itself where `GEMINI_API_KEY` is set, and `ai_research` is on until an operator turns it off, since without a
key it costs nothing.

One meter hangs on the model and counts every call once, for all limits: the most it can cost before it is made and the real cost
after, at `AI_INPUT_USD_PER_MILLION` and `AI_OUTPUT_USD_PER_MILLION`. A call has to fit all of these, or it is not made:

- the AI budget of the organisation for the month (`ai_cost`, see Plans and usage), for all uses together. It is set by the plan or an operator.
- the caps in the settings of each switch: one person's day (UTC) and the organisation's month (India), each for that use alone.

`ai_usage` keeps each call with its person, use and cost. A call that the provider refused costs nothing, and one that was cut off stays
counted in full. New research is refused at once when the budget or a cap is used up.

The API runs queued research itself. Where `python -m harness_api.worker` runs, set `RESEARCH_IN_API=false`, as
`compose.yaml` and `scripts/dev.sh` do.

## Background processes (internal)

`python -m harness_api.market` (port 8002), `.core` (8001) and `.worker` (8003). SIGTERM ends each one, and the API,
within 30 seconds with exit code 0. `market` and `core` never import an AI client.

`market` sends live prices on the Redis channel `harness:quotes`, and real ones on `harness:quotes:real`. Read them with
`QuoteReader` (`synthetic=False` for the real ones) from `harness_api.market.channel`: `reader.hub.latest` has the newest price of each stock, and `reader.current` is false when
`market` or Redis is gone. `reader.quality()` also knows which prices are old, and `reader.builder` holds the one-minute
bars made from the prices heard, and `reader.hub` passes on their corrections. Nothing queues, so a price can be skipped.
Orders, fills and bars never go this way.

`worker` asks WorldMonitor for news every five minutes, as the job `collect_events:<time>`, and stores what is new with
the stocks it bears on. The API stores new events too when someone opens the news, so it also works without a worker.

From 30 minutes after the close of each trading day it checks every paper account of every active organisation, as the job
`paper_day:<day>:<organisation>`, or `paper_day:<day>:<account>` for a trader's own, and changes nothing in it: the books against the trades, and each fill since the check
before against that day's prices. It waits until the day's prices are in and the account has reached the day, which
without `core` takes someone using the account. The job's `progress` is the report: `{"account","checked_at","fills","ok",
"difference_count","differences":[..50 at most]}`, where `fills` is how many fills it compared with the prices. A
difference ends the job as `failed`. `GET /api/v1/status` shows the newest check of the caller's account. A day on which no worker ran has none,
and is not checked later. `python -m harness_api.paper_run report` counts the clean days of the shared account: [paper-run](validation/paper-run.md).

| Method and path | Returns |
|---|---|
| `GET /healthz` | 200 `{"status":"ok"}`, process is up |
| `GET /readyz` | `{"ready": bool}`: 200 when it can do its job, else 503. `market` is ready while prices come in and go out, or when it has no feed to run. `core` is ready only after recovery |
| `GET /metrics` | Prometheus text |

## Forecast models

What the Models screen of the admin uses. Every route needs an operator and the integration `lightgbm`. Those that change something also need
a recent sign-in. They show how a model was tested, and never a forecast.

| Method and path | Returns |
|---|---|
| `GET /api/v1/admin/models` | `{"models":[Model],"trainings":[Training],"stage_changes":[...],"prices":{"ready","is_sample","source","as_of","detail"},"specs":[{"spec","horizon","target","loss"}]}`, newest first |
| `GET /api/v1/admin/models/{id}` | `{"model":Model,"report":Report\|null}`: checks, the simple rules on the same sessions, calibration and test periods. Null for a model from before migration 0083 |
| `POST /api/v1/admin/models/trainings` body `{"spec","features"?:"core"\|"core+alpha158"}` | 202 `Training`. The larger set needs the integration `qlib`, else 409 `integration_off`. 409 `conflict` when the same one waits or runs, or when the prices can't be used |
| `POST /api/v1/admin/models/trainings/{id}/cancel` | `Training`. 409 `conflict` when it has ended |
| `POST /api/v1/admin/models/{id}/stage` body `{"stage":"shadow"\|"active"\|"retired","reason"}` | 202 with the model, whose `moving_to` is set until the worker is done. 409 `conflict` for `active` while a check fails |
| `GET /api/v1/admin/experiments` | `{"experiment","runs":[Run],"attempts":{spec:int},"is_complete":bool,"read_at","problem":str\|null}` from MLflow, newest first, 200 at most. Needs the integration `mlflow`. While its server is down, the last answer with `problem`, or 503 |
| `GET /api/v1/admin/experiments/{run_id}` | `{"run":Run,"settings":{},"calibration_error":{}}` |

- A training runs in the worker, in a process with a time and a memory limit. Its model starts as a `candidate`. Nothing promotes one by itself.
- With made-up prices a training works too, and the check `real_data` fails, so such a model can't be promoted.
- With real prices the universe is the most traded stocks of each past quarter, with those that left later. The check `no_survivorship_bias`
  fails when the price store didn't keep enough of them.
- MLflow only keeps and compares runs. Which model is in use stands in the app's own table, and an answer never holds the server's address.
