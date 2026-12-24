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
class BhavcopyProvider     # reads the oq_data Parquet store; empty store -> ToolError that says so
class UnknownSymbol(ToolError)

# harness/calendar.py    SessionCalendar: like oq_core's, but raises CalendarGap for a year with no holiday list
# harness/quality.py     check_bars(...) -> list[QualityIssue]   (missing session, bad OHLC, zero volume, stale, jump)
# harness/regime.py      market_regime(provider, as_of=None) -> MarketRegime
# harness/screener.py    screener(provider, limit=..., offset=0) -> ScreenerData
# harness/research.py    BacktestSpec, BacktestReport, run_backtest(provider, spec), factor_ic(...)
# harness/paper.py       PaperAccount, RiskLimits, AccountSnapshot, OrderTicket, OrderView, to_state()/from_state()
# harness/sample/        SampleMarket (the ports, on SyntheticProvider prices), recorded_day(), read_trades(), ReplayQuotes
# harness/connectors.py  MarketConnector(provider), ResearchConnector(provider, on_run=None), PaperConnector(account)
```

Tool names: `list_instruments`, `get_price_history`, `get_market_overview`, `get_market_regime`, `run_backtest`,
`replay_backtest`, `start_backtest`, `get_backtest`, `get_factor_ic`, `get_paper_account`, `draft_paper_order`, `cancel_paper_order`. WorldMonitor's
connector lives in the API and adds `get_world_events`, `get_world_market_data`. The API also adds `get_service_status`
`get_stock_forecast` and `get_forecast_rankings`, which read the saved forecasts, and `get_paper_performance`, which reads the saved history.
`packages/market` adds `get_company_announcements {symbol, limit, as_of}`: its data is `AnnouncementList` below.

## `apps/api` (FastAPI, port 8000)

All JSON is snake_case. The web app's types come from this API: after a change to its shapes, run
`scripts/generate-api-types.sh` and commit `apps/web/src/api/schema.gen.ts`. CI fails while that file is old.

Money and prices of the paper account are decimal text, such as `"100000000.01"`, because a JSON number
can't hold every amount: all rupee fields of `AccountSnapshot`, `OrderView`, `OrderTicket`, `RiskLimits` (also
`tick_size`), `LimitUse` and drafts. A ticket's `price` and `trigger_price` are also accepted as numbers. Share counts
are whole numbers. Market prices and backtest results are numbers, since nothing is booked from them.

Errors: `{"error": {"code": "...", "message": "plain sentence"}}`.
`X-Request-ID` is the trace id. The OpenAPI document is at `/api/openapi.json`, behind login.

| Method and path                                                                                        | Returns                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /healthz`                                                                                         | `{"status":"ok"}`, process is up                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `GET /readyz`                                                                                          | `{"status":"ok"\|"degraded","checks":{"database":"ok"\|"down","redis":"ok"\|"down"\|"not_configured","books":Books,"accounts":Books},"detail":str\|null}`. `accounts` is the worst of the books of every other organisation, looked at every 10 seconds at most. No login, so `detail` is a fixed sentence about the books that names nobody. The reason of a stop is in `/services`                                                                                           |
| `GET /metrics`                                                                                         | Prometheus text: `http_requests_total`, `http_request_duration_seconds`, `worldmonitor_unknown_categories_total` the `monitoring_*` numbers of the alerts, and those of the process, such as its memory. No login; nginx hides it                                                                                                                                                                                                                                              |
| `GET /api/v1/services`                                                                                 | `{"services":[ConnectorStatus and "setup":str\|null], "chat":{"mode":"gemini"\|"commands","model":str\|null}, "live_trading": false, "trading":{"state","reason","books":Books,"differences":[str]}}`. `setup` names the settings and commands that switch a service on, for an admin only; `detail` never does                                                                                                                                                                |
| `GET /api/v1/status`                                                                                   | `StatusView` below: each part of the app and the age of its data, in words for a customer. It names no setting                                                                                                                                                                                                                                                                                                                                                                 |
| `GET /api/v1/guide`                                                                                    | `GuideView` below: the caller's first steps                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `POST /api/v1/guide` body `{"hidden":bool}`                                                            | `GuideView`. Closes the guide on every computer of this person, or brings it back. Any role may                                                                                                                                                                                                                                                                                                                                                                                |
| `GET /api/v1/preferences/workspace`                                                                    | `{"workspace":Workspace\|null,"version":0}`: how the caller arranged the app, with their other watchlists and saved screens. Null until one was saved                                                                                                                                                                                                                                                                                                                          |
| `POST /api/v1/preferences/workspace` body `{"workspace":Workspace,"version":int}`                      | the saved one with its new `version`, by the same rule as the watchlist: 409 when `version` isn't the newest. Any role may                                                                                                                                                                                                                                                                                                                                                     |
| `POST /api/v1/admin/export` body `{}`                                                                  | a ZIP file: what everyone in the caller's organisation shares, and its activity log. An admin with a recent login; see data and closing an account                                                                                                                                                                                                                                                                                                                             |
| `GET /api/v1/tools`                                                                                    | `{"tools":[{"name","description","effect","connector","input_schema"}]}`                                                                                                                                                                                                                                                                                                                                                                                                       |
| `POST /api/v1/tools/{name}` body `{"arguments":{}}`                                                    | `ToolResult`. A viewer may run the tools whose `effect` is `read`, but not `run_backtest`                                                                                                                                                                                                                                                                                                                                                                                      |
| `GET /api/v1/market/instruments`                                                                       | `{"instruments":[Instrument],"meta":DataMeta}`. A BSE listing has the symbol `BSE:INFY` and comes after the NSE ones. That symbol works for bars, live prices, orders, alerts and the watchlist. Both listings of a company count as one stock for the largest position and for a stock that is switched off. Rankings, the screener, backtests of every stock and forecasts have each company once, by its NSE prices. Sample prices have both exchanges, `bhavcopy` only NSE |
| `GET /api/v1/market/overview`                                                                          | `OverviewData` below                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `GET /api/v1/market/bars/{symbol}?days=180&interval=1d`                                                | `{"symbol","interval","bars":[Bar],"meta":DataMeta}`. `interval` `1m`, `5m`, `15m` or `1h` gives today's bars from the live feed; see live prices below                                                                                                                                                                                                                                                                                                                        |
| `GET /api/v1/market/quotes?symbols=A,B`                                                                | `QuoteBatch`: the newest live prices; see below                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `GET /api/v1/market/stream?symbols=A,B`                                                                | server-sent events `quotes`, each a `QuoteBatch`: all asked for first, then what changed                                                                                                                                                                                                                                                                                                                                                                                       |
| `GET /api/v1/market/regime?as_of=2026-06-30`                                                           | `MarketRegime` below. No `as_of` means the newest session; before 1990 is 422                                                                                                                                                                                                                                                                                                                                                                                                  |
| `GET /api/v1/market/screener?limit=500&offset=0`                                                       | `ScreenerData` below, one row a stock in the order of `/market/instruments`. `limit` is at most 5000                                                                                                                                                                                                                                                                                                                                                                           |
| `GET /api/v1/market/announcements?symbols=TCS,INFY&limit=50`                                           | `AnnouncementFeed` below: several companies in one list, newest first. Without `symbols`, every company. `limit` is at most 200                                                                                                                                                                                                                                                                                                                                                |
| `GET /api/v1/market/announcements/{symbol}?limit=10&as_of=2026-12-21`                                  | `AnnouncementList` below, newest first. `limit` is at most 50. `as_of` is optional: only what was public by the end of that day in India                                                                                                                                                                                                                                                                                                                                       |
| `GET /api/v1/data/status`                                                                              | `{"sources":[DailySourceStatus]}`, one for each source in `DAILY_PRICES`                                                                                                                                                                                                                                                                                                                                                                                                       |
| `GET /api/v1/intelligence/events?symbols=TCS,INFY&sector=IT&category=economic&severity=high&limit=30`  | `{"events":[Event],"meta":{"source","as_of","health","detail"}}`, newest first from the stored events. Every filter may be left out, and an event must fit all that are given. `limit` is at most 100. With WorldMonitor off or down it is still 200 with what is stored, and `health` is `"not_configured"` or `"down"`                                                                                                                                                       |
| `GET /api/v1/intelligence/impacts?symbol=&limit=10`                                                    | `{"events":[LinkedEvent],"note","meta":{"source","as_of","synthetic","stocks_synthetic","detail"}}`, newest first: which stocks the headlines could touch and why. WorldMonitor off -> made-up sample headlines with `synthetic:true`; set up but down -> 400 `tool_error`, never sample news; unknown symbol 404                                                                                                                                                              |
| `GET /api/v1/forecasts/stocks/{symbol}?horizon=5`                                                      | `StockForecasts`: the newest answer for each horizon, or for one. Nothing saved -> 200 with empty lists                                                                                                                                                                                                                                                                                                                                                                        |
| `GET /api/v1/forecasts/stocks/{symbol}/history?horizon=5&limit=60`                                     | `ForecastHistory`, newest first, each with what followed. `limit` is at most 250                                                                                                                                                                                                                                                                                                                                                                                               |
| `GET /api/v1/forecasts/rankings?horizon=5&allow_experimental=false`                                    | `ForecastRankings` of the newest session. Without `allow_experimental` only an `active` model is ranked                                                                                                                                                                                                                                                                                                                                                                        |
| `POST /api/v1/research/backtests` body `BacktestSpec`, and `"strategy_version":int\|null,"force":bool` | 202 `BacktestRun`, `queued`; 200 when the same run is done already; 400 when it can't work, 429 when too many wait                                                                                                                                                                                                                                                                                                                                                             |
| `GET /api/v1/research/backtests` / `/{id}`                                                             | `{"runs":[BacktestRunSummary],"jobs":[BacktestJob]}` / `BacktestRun`. Only your own. `engine` of a summary is `paper` (with the risk limits of the paper account) or `quick` (an estimate without them)                                                                                                                                                                                                                                                                        |
| `POST /api/v1/research/backtests/{id}/cancel`                                                          | `BacktestRun`; 409 if it is done or has failed                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `GET /api/v1/paper/account`                                                                            | `AccountSnapshot`                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `GET /api/v1/paper/risk`                                                                               | `RiskView`: every limit and how much of it is used                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `GET /api/v1/paper/performance`                                                                        | `PaperPerformance`: the daily equity curve, return, risk and a benchmark                                                                                                                                                                                                                                                                                                                                                                                                       |
| `GET /api/v1/audit?before=120&limit=100&person=&since=&until=&kind=orders`                             | `{"entries":[AuditEntry],"next":int\|null}`, newest first. `next` is the `before` of the following page; `limit` is at most 200. `person` is the start of a name and finds what they did and what is about them; `owner` finds the nameless login. `since` and `until` are days in India (`2026-12-22`), both included. `kind` is `orders`, `safety` (stops and limits), `people` (sign-ins and users) or `system` (the app itself)                                            |
| `GET /api/v1/paper/orders?limit=50&cursor=`                                                            | `{"orders":[OrderView],"next_cursor":str\|null}`, newest first. Send `next_cursor` as `cursor` for older ones; null means there are none. `limit` is at most 200                                                                                                                                                                                                                                                                                                               |
| `POST /api/v1/paper/orders` body `OrderTicket` with a `client_order_id`                                | `OrderView`. The same id again returns the first order. A refused order is 200 with `status:"REJECTED"`, `reason_code` and `reason`                                                                                                                                                                                                                                                                                                                                            |
| `DELETE /api/v1/paper/orders/{id}`                                                                     | `OrderView`                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `POST /api/v1/paper/kill-switch` body `{"engaged":bool,"reason":str}`                                  | `AccountSnapshot`                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `POST /api/v1/paper/trading-state` body `{"state":"ACTIVE"\|"REDUCING"\|"HALTED","reason":str}`        | `AccountSnapshot`; 409 while the books or a loss limit block it                                                                                                                                                                                                                                                                                                                                                                                                                |
| `POST /api/v1/paper/limits` body `{"limits":RiskLimits,"reason":str}`                                  | `AccountSnapshot`. Send every limit, with the `version` you edited; 409 when that isn't the newest                                                                                                                                                                                                                                                                                                                                                                             |
| `POST /api/v1/paper/drafts/{id}/confirm` `{"draft_hash"}`                                              | `OrderView`; see drafts below                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `DELETE /api/v1/paper/drafts/{id}`                                                                     | 204; 409 if already confirmed                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `GET /api/v1/analysis/stream?symbols=A,B`                                                              | server-sent events `update` `{"analyses":[Analysis],"events":[Event]}`: all asked for first, then what changed. No `symbols` means every watched stock. Unknown symbol 404                                                                                                                                                                                                                                                                                                     |
| `GET /api/v1/preferences/layouts`                                                                      | `{"layouts":[Layout]}`, by name: the caller's own                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `POST /api/v1/preferences/layouts` body `Layout`                                                       | `Layout`. Replaces the one of the same name, whatever its capitals; 409 with 30 already                                                                                                                                                                                                                                                                                                                                                                                        |
| `DELETE /api/v1/preferences/layouts?name=`                                                             | 204; 404 unknown                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `GET /api/v1/preferences/layouts/shared`                                                               | `{"layouts":[SharedLayout]}`, by name: what people in the caller's organisation shared                                                                                                                                                                                                                                                                                                                                                                                         |
| `POST /api/v1/preferences/layouts/shared` body `{"name":str}`                                          | `SharedLayout`: a copy of the caller's own layout of that name, in place of an earlier one. Later changes don't reach the copy until it is shared again. 404 unknown; 409 with 100 in the organisation. To copy one, save its `layout` as your own under a free name                                                                                                                                                                                                           |
| `DELETE /api/v1/preferences/layouts/shared/{id}`                                                       | 204; 404 unknown; 403 someone else's, unless for an admin                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `PUT /api/v1/preferences/layouts/start` body `{"id":str\|null}`                                        | 204; 404 unknown. For an admin: which shared layout people start with who have no workspace saved yet. Null is the usual screen                                                                                                                                                                                                                                                                                                                                                |
| `GET /api/v1/preferences/watchlist`                                                                    | `{"symbols":["RELIANCE"]\|null,"version":0}`: the caller's own, in their order. Null until one was saved                                                                                                                                                                                                                                                                                                                                                                       |
| `POST /api/v1/preferences/watchlist` body `{"symbols":[..500 at most],"version":int}`                  | the saved list with its new `version`. Send the `version` you changed, 0 for the first; 409 when it isn't the newest: read it again and put your change on top. Any role may                                                                                                                                                                                                                                                                                                   |
| `POST /api/v1/chat` body `{"conversation_id":str\|null,"message":str,"retry":false}`                   | server-sent events, below. `retry` answers the last question of the chat again, in place of its first answer. It does nothing when the message is another one                                                                                                                                                                                                                                                                                                                  |
| `GET /api/v1/chat/conversations` / `/{id}`                                                             | list / `{"id","title","messages":[ChatMessage]}`. Only your own. The list has the newest 100; `?search=` looks in the titles and in what was written                                                                                                                                                                                                                                                                                                                           |
| `PATCH /api/v1/chat/conversations/{id}` body `{"title":str}`                                           | the conversation, as in the list                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `DELETE /api/v1/chat/conversations/{id}`                                                               | 204. Its messages go with it; orders, alerts and runs that came from it stay                                                                                                                                                                                                                                                                                                                                                                                                   |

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
//   means that a job has waited longer than 10 minutes. With the database down, "data" has no forecasts and news.
// GuideView {"hidden":bool,"workspace":[{"key","done"}],"you":[{"key","done"}]}. "workspace" is empty unless the caller is an admin,
//   and "you" has only what the caller's role may do. "done" comes from what is stored, never from a tick.

// QuoteBatch
{"quotes":[{"symbol":"ZELQORA","last":101.5,"open":100.0,"high":102.0,"low":99.5,"prev_close":100.5,"volume":1200,
 "time":"ISO, UTC","quality":"ok|stale|suspect|simulated"}],"meta":DataMeta}
// Live prices. With no live feed all three answers are 404 `not_found`: use daily prices. `symbols` takes `INFY`,
// `NSE:INFY` or `BSE:INFY`. A stock that is unknown, has no live price yet or has no known previous close is left out,
// so `quotes` can be empty. `open`, `high`, `low` and `volume` count from when the feed started.
// The stream has no sequence numbers: a new connection starts with every price again. A slow reader skips to the newest
// price. A price that grows old is sent again with `quality:"stale"`. A comment line comes at least every 15 seconds.
// Intraday bars are {"time":"ISO, UTC","open","high","low","close","volume"}, counted from 09:15 IST, the last one still
// open. They cover the newest day the feed saw and `days` is ignored. They start with the feed, or with the API where
// prices come over Redis, and there a high or low that lasted under 0.05 seconds can be missing. `meta.issues` says when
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
{"source":"sample|nse|bse","synthetic":false,"last_complete_session":"2026-12-21"|null,"expected_session":"2026-12-22"|null,
 "late":true,"gap_count":1,"gaps":[{"day":"2026-12-22","status":"waiting|missing|failed","detail":str|null}],"rows":2100,
 "rejected_rows":1,"rejected":[{"line":7,"symbol":"INFY","reason":"..."}],"updated_at":"ISO"|null,"problem":str|null}

// Layout: a saved screen, without stocks or orders. "panels" may name one that this version lacks: skip it and say so.
// Null in "chart" keeps what is on the screen. A share is a percent of its group.
{"version":1,"name":"Morning","panels":["watchlist","orders"],"sizes":{"columns":{"left":19,"centre":58,"right":23}},
 "chart":{"timeframe":"1d"|null,"style":"candles|line"|null,"indicators":{"rsi":true}},
 "sections":null|{"left":["markets","movers"],"dock":["positions","orders"]}}
// "sections" says what stands in each place of the screen, in order. What it doesn't name is hidden. A layout from before
// this field has none, or null: the places stay as they are.

// SharedLayout. "made_by" is null for the owner's own login. It stays when its maker leaves, until an admin removes it
{"id":"...","made_by":"asha"|null,"is_mine":false,"is_start":false,"shared_at":"ISO","layout":Layout}

// Workspace: how one person arranged the app. Other people of the organisation never see it
{"arrangement":null|{"sections":{"left":["markets"],"dock":["orders"]},"sizes":{"columns":{"left":19,"centre":58,"right":23}}},
 "columns":{"screener":["last","sector"]},                                    // a table that isn't named shows what fits
 "watchlists":[{"name":"Banks","symbols":["HDFCBANK"]}],                      // 20 at most, with 100 stocks each
 "screens":[{"name":"Dips","exchange":"NSE"|"BSE"|null,"text":"","sector":"Banks"|null,"presets":["oversold"],"sort":"rsi_14",
             "descending":false}]}                                            // 30 at most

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
{"rows":[{"symbol":"ZELQORA","name":"...","sector":"IT","last":101.5,"change_pct":0.42,"volume":1200,"rsi_14":55.1|null,
 "sma_50":98.2|null,"high_52w":120.0,"low_52w":80.5}],"total":40,"meta":DataMeta}
// From daily bars up to `meta.as_of` only, adjusted as `meta.adjusted` says. `change_pct` is from the stock's previous close.
// `rsi_14` is Wilder's over at most 400 days, null under 15 sessions. `sma_50` is null under 50 sessions. The 52-week high
// and low use the day's high and low of the last 365 days, or since listing. A stock with no price in the newest session
// or none before it has no row, and `meta.issues` names it.

// AnnouncementList: what a company told NSE. "category", "subject" and "attachment" are untrusted text.
{"symbol":"INFY","announcements":[{"date":"2026-12-21","category":"Board Meeting","subject":"...","attachment":null|"https://..."}],
 "meta":{"source":"...","as_of":"ISO","synthetic":false,"rejected":0,"issues":[str]}}
// It comes from the files of `oq sync-announcements`; with none, it is a made-up sample. "rejected" counts the invalid rows
// of the files. They hold a day and no time, so a row counts as public from the end of its day in India, or from when its
// file was written if that was earlier.

// AnnouncementFeed {"announcements":[as above, and "symbol"],"more":bool,"meta":as above}. "more" says that older ones are left out.

// BacktestSpec
{"strategy":"momentum|mean_reversion|equal_weight","symbols":[]|null,"start":null,"end":null,"lookback":126,"top_n":5,
 "rebalance_days":21,"initial_capital":1000000,"costs":"zerodha","slippage_bps":5}
// BacktestReport: {"spec","metrics":{"net_cagr","gross_cagr","net_sharpe","net_max_drawdown","annual_turnover","cost_drag",
//   "total_cost_inr","final_net_value"},"costs":{"brokerage","stt","exchange","sebi","gst","stamp_duty","slippage","dp"},
//   "equity":[{"date","gross","net","benchmark"}],"folds":[{"fold","test_start","test_end","net_return","benchmark_return","net_sharpe"}],
//   "warnings":[str],"meta":DataMeta,"engine":"quick|paper","strategy_version":1|null,"figures":{}|null,"run_card":{}|null}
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
// OrderView {"id","symbol","side","quantity","filled_quantity","order_type","status":"OPEN|PARTIAL|COMPLETE|CANCELLED|REJECTED",
//   "state":OrderState,"average_price","charges","reason":null,"reason_code":null,"limits_version":1,"strategy_id":null,"placed_at","filled_at":null,"synthetic":true}
//   `filled_at` is the session close it last filled at, not when the app noticed. Null when nothing filled, and on orders
//   that filled before it was kept.
// AccountSnapshot {"cash","equity","starting_cash","realised_pnl","unrealised_pnl","charges_paid",
//   "positions":[{"symbol","quantity","average_price","last_price","market_value","unrealised_pnl","sellable_quantity"}],
//   "orders":[OrderView],"limits":RiskLimits,"trading_state":"ACTIVE|REDUCING|HALTED","trading_state_reason":null,
//   "kill_switch":{"engaged":false,"reason":null},"synthetic":true,"as_of":"date"}
// kill_switch.engaged is true exactly when trading_state is HALTED.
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
//   never worked out again from later prices. `max_drawdown` is 0 or below. `volatility` and `sharpe` are for 252 sessions,
//   with a risk-free rate of 0. The benchmark holds every stock listed today in equal weight, rebalanced daily, without charges,
//   from 100. `excess_return` is `total_return` less the benchmark's.
// Only the entries of your own organisation. The numbers run through all of them, so they have gaps where another organisation has some.
// "actor" of a sign-in or sign-out is the session it began or ended, "session:asha:1a2b3c4d". A refused one is "anonymous", or
// "anonymous:asha" when that name exists.
// AuditEntry {"seq","at","actor":"session:1a2b3c4d/chat","action":"order.place","reason":null,"limits_version":1|null,"trace_id":null,"orders":[AuditOrder],
//   "user":"ravi"|null,"user_change":{"role_before":"viewer"|null,"role_after":"trader"|null,"done":["turned_off|turned_on|new_password|temporary_password"]}|null}
// "user" is whose account or sign-in it is about. "user_change" is there when an admin asks and a user was added, changed or
//   removed: a role is null on the side that has none, and on both when it stayed the same.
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
rules can't place gets an answer that says so. It names no setting, since customers read it too. Text from outside is never repeated in such an
answer, only shown in the tool's `data`. These commands work in both modes: `/help`, `/market`, `/quote RELIANCE` (or `quote RELIANCE`),
`/price RELIANCE`, `/forecast RELIANCE`, `/backtest momentum`, `/replay momentum`,
`/portfolio`, `/buy INFY 10`, `/sell INFY 10`, `/news`, `/impacts [SYMBOL]`, `/services`. Same registry, same stream.
With a key, the app reads the finished answer once more. When it gives a chance in percent that no tool result, question or
earlier message holds, or leaves out the track record of a forecast, the app adds a sentence that says so.
`propose_alert {symbol, condition, level}` and `propose_watchlist_change {action, symbols}` change nothing. Their data is
`{"proposal":{"kind":"alert","symbol","alert":{"name","instrument_id","trigger"}}}` or
`{"proposal":{"kind":"watchlist","action":"add"|"remove","symbols"}}`. The web app shows a card, and the person's press calls
`create_alert` with `alert`, or changes the watchlist in the browser. The chat may use them only when the person's own
message is about an alert or the watchlist, and it can never call `create_alert` itself.

A tool in the chat needs the same role as in `POST /tools/{name}`.

In both modes, a `simulate` tool runs only when the person's own message in this turn asks for it.

Slash commands work in both modes. `/buy X 10 limit 1500` and `/cancel ID` also exist. Demo symbols are
invented (for example `ZELQORA`), so real tickers are unknown until a real provider is set. The stream
sends a `: still working` comment line every 15 seconds.

```jsonc
// ChatMessage {"id","role":"user|assistant","content","tool_calls":[{"call_id","name","arguments","ok","result"|"error"}],"created_at"}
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
- A `client_order_id` works once. When its order is too old to be kept (newest 1000), a repeat gives 400 `tool_error`
  and places nothing.
- A backtest that is posted runs in a worker, with whole-share orders through the paper account (`engine` is `paper`).
  Read `/{id}` or the list once a second while it is `queued` or `running`; `progress` counts sessions. A `running`
  one with `cancel_requested` ends within two seconds. `jobs` has the runs without a report: all that wait or run,
  and a day of those that failed or were cancelled. The same spec on the same prices, strategy version and code
  keeps its id for each person, and runs again only with `force`, or after it failed or was cancelled. No worker means it stays `queued`.
- `run_backtest` in the chat is the quick estimate (`engine` is `quick`) and answers at once. Its numbers differ, so
  don't compare the two. `start_backtest` and `get_backtest` are the background run.
- `figures` and `run_card` come from `packages/backtest`; its README says what is in them. `dp` is the depository charge.
  The web app reads `orders_filled`, `orders_refused` and `orders_cancelled` (a count for each reason) and `stopped_on`
  of `figures`, and `versions`, `commit`, `uncommitted`, `result_hash` and `spec.limits` of `run_card`.
- Backtest metrics are fractions (0.12 is 12%) and can be null. `change_pct` and `max_position_pct` are percentages.
- Status codes: unknown symbol 404 (400 inside a tool or backtest), finished order cancelled again 409 (so is one whose
  outcome isn't confirmed),
  bad input 422, `/readyz` 503 when the database is down, 429 with `Retry-After` when too fast.
- 503 `unavailable`, `core_unavailable` and `not_writer` mean nothing was changed. 503 `outcome_unknown` means the save
  may or may not have happened: show it as unknown, not failed, and read the account before sending the order again.
- Every code is in `harness_api/errors.py`, and the OpenAPI document lists for each route which ones it can send.

`status` is a short form of `state`, the exact one (`harness.orders.VIEW_STATUS`):

| `status`    | `state`                                                             |
| ----------- | ------------------------------------------------------------------- |
| `OPEN`      | `INITIALIZED`, `SUBMITTED`, `ACCEPTED`, `CANCEL_PENDING`, `UNKNOWN` |
| `PARTIAL`   | `PARTIALLY_FILLED`                                                  |
| `COMPLETE`  | `FILLED`                                                            |
| `CANCELLED` | `CANCELED`, `EXPIRED`                                               |
| `REJECTED`  | `DENIED` (by our own limits), `REJECTED` (by the venue)             |

## Real-time analysis (`packages/analysis`)

Tools: `get_quote`, `get_live_analysis`, `scan_live_analysis`, `get_analysis_events`. Chat commands `/analyze SYMBOL` and `/scan`.
The fields of `Analysis` and `Event` are in `harness_analysis/types.py`. `status` is `live`, `stale` or `closed`.
The summary of `get_live_analysis` names the newest candlestick pattern, if there is one.
A score describes past prices. It is not a forecast, not advice, and never places or drafts an order.
`LIVE_SAMPLE_TICKS_PER_SECOND` (default 40) sets the made-up price feed; 0 turns it off.

## Alerts (`packages/monitoring`)

The API checks alerts on the live prices and keeps them in `MONITORING_DB`, an SQLite file. Every later organisation has a file
of its own beside it, `monitoring-<id>.db`. The channels in the settings are the first one's. An admin sets those of their own organisation
with the routes below. Alerts are tools, run with
`POST /api/v1/tools/{name}`; `data` is what the table says. Trader rights, but for the two lists.

| Tool                                                                         | Arguments                                 | `data`                                                        |
| ---------------------------------------------------------------------------- | ----------------------------------------- | ------------------------------------------------------------- |
| `create_alert`                                                               | `AlertSpec`                               | `{"alert":Alert}`                                             |
| `list_alerts`                                                                | `{"status"?,"instrument_id"?,"limit"?}`   | `{"alerts":[Alert]}`, newest first, without deleted ones      |
| `set_alert_enabled`                                                          | `{"alert_id","enabled":bool}`             | `{"alert":Alert}`                                             |
| `delete_alert`                                                               | `{"alert_id"}`                            | `{}`                                                          |
| `list_notifications`                                                         | `{"unread_only"?,"before_seq"?,"limit"?}` | `{"notifications":[Notification],"unread":int}`, newest first |
| `mark_notifications_read`                                                    | `{"notification_ids":[str]}`              | `{"changed":int}`                                             |
| `list_forecasts`, `get_forecast`, `get_forecast_scorecard`, `list_audit_log` | see `GET /api/v1/tools`                   | the forecast record and who changed an alert                  |

```jsonc
// AlertSpec {"name","instrument_id":"NSE:INFY","trigger":{"kind":"price_level","side":"above|below","level"}
//   |{"kind":"percent_move","direction":"up|down|either","pct","window_seconds"?}|volume_jump|indicator|stale_feed,
//   "severity"?,"channels"?,"repeat"?:"once|every","expires_at"?,"quiet"?, ...}
// Alert = AlertSpec with every field, and {"id","status":"active|paused|done|archived","created_at","fired_on_sample":bool}.
//   Decimals are text. A sample price fires a "once" alert once but leaves it active, since it still waits for a real price.
// Notification {"seq","id","kind","title","body","severity":"info|warning|critical","instrument_id":str|null,"ref_id":str|null,
//   "is_sample":bool,"created_at","read_at":str|null}. `title` and `body` can quote outside text: show them as plain text.
```

- Without `channels`, an alert goes to `in_app` and to each channel that is set up when it is made: `telegram`, `email`,
  `webhook`. With none set up, nothing leaves the app.

| Where they go: method and path              | Body                      | Returns                                                                                                                                        |
| ------------------------------------------- | ------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/v1/alert-targets`                 |                           | `Targets = {"targets":[{"channel":"email\|webhook\|telegram","available":bool,"set":bool,"enabled":bool,"confirmed":bool,"shown":str\|null}]}` |
| `PUT /api/v1/alert-targets/email`           | `{"address"}`             | `Targets`. Mails a code there. No alert goes to it before the next call                                                                        |
| `POST /api/v1/alert-targets/email/confirm`  | `{"code"}`                | `Targets`; 409 for a wrong code                                                                                                                |
| `PUT /api/v1/alert-targets/webhook`         | `{"url"}`                 | `Targets` with `signing_key`, shown this once. 409 for an address in a private network                                                         |
| `PUT /api/v1/alert-targets/telegram`        | `{"bot_token","chat_id"}` | `Targets`                                                                                                                                      |
| `PATCH /api/v1/alert-targets/{channel}`     | `{"enabled":bool}`        | `Targets`; 404 when it isn't set                                                                                                               |
| `DELETE /api/v1/alert-targets/{channel}`    |                           | `Targets`                                                                                                                                      |
| `POST /api/v1/alert-targets/{channel}/test` |                           | 204 once a message arrived; 409 says why it didn't                                                                                             |

- For an admin, and changes need a login under 5 minutes old. What sends a message or looks up an address is limited to 5 a minute.
- What was given is encrypted with `ALERT_TARGETS_SECRET` and no answer has it again; `shown` is the address, the host or the chat. Without
  that key nothing can be set (409, `available` is false).
- E-mail leaves through the server's own mail server, so nobody names a host. A webhook must be https and on the public internet. That is
  looked at when it is saved and again at every send, which goes to the address that was checked, and redirects are not followed.
- The first organisation's own target takes the place of the one in the settings.
- `event` and `daily_loss` alerts are refused (400): alerts get no news and no account results yet. Without live prices, all are, and the `monitoring` service says `not_configured`, so the web app keeps price alerts in the browser.
- One process checks and sends, held by a lock beside the file. On sample prices, times are those of the sample clock.
- From the chat, alerts can be read but not changed.

## When paper orders fill

- An order never fills when it is placed. It comes back `OPEN` (or `REJECTED`) and is tried at the next
  close. If it doesn't fill there it ends: `CANCELLED`, with the reason. Placed in the last half hour
  of a session (from 15:00 IST on a normal day) or later, it is for the next session. Screens should
  say "waits for the next session's close".
- On a day without a session an order is `REJECTED` with `reason_code` `NO_SESSION`. The reason names
  the holiday and the next session. Weekends count too, and so does a year with no holiday list,
  unless the prices are sample prices.
- With `MARKET_PROVIDER=bhavcopy` and `INSTRUMENTS_FILE`, tick, lot and price band are those of the day
  the order is for (`TICK_SIZE`, `LOT_SIZE`, `CIRCUIT_BAND`), and a stock that isn't in the file is
  refused (`NOT_TRADABLE`). A narrower band in the account's limits still counts. Without the file,
  the account's limits count alone.
- Each fill pays the NSE delivery charges of its day, each item rounded to the paisa. The DP charge
  is taken once for each stock and day.
- A split or bonus changes the shares held from the morning of its ex-date, pays cash for any part of
  a share, and cancels the orders placed before it (`reason_code` `CORPORATE_ACTION`).

## Login

No token ever reaches the browser. FastAPI does the login and, when `WEB_DIST_DIR` is set, serves the built web files.

| Method and path                                         | Body                                                                                                                     | Returns                                                                                                                                                                                                                                                                   |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/v1/session`                                   |                                                                                                                          | `SessionView`, always open                                                                                                                                                                                                                                                |
| `POST /api/v1/session`                                  | `{"name":str\|null,"password":str,"organisation"?:str\|null}`                                                            | 204 and an httpOnly, SameSite=Strict cookie `harness_session`; 202 `{"next":"code"}` and a cookie `harness_login_step` when a code is needed; 401 `wrong_password`; 403 `account_off`; 429 after too many tries, with `Retry-After`; 409 `login_off` with no password set |
| `POST /api/v1/session/code`                             | `{"code":str}`                                                                                                           | 204 and `harness_session`; 401 `wrong_code`, or 401 `unauthorized` when the five minutes after the password are over. The code is six digits from the authenticator app, or a recovery code                                                                               |
| `DELETE /api/v1/session`                                |                                                                                                                          | 204, cookies cleared                                                                                                                                                                                                                                                      |
| `GET /api/v1/session/ways?organisation=beta`            |                                                                                                                          | `{"forgot_password":bool,"company":str\|null}`: what that sign-in address offers besides a password. Always open. An unknown organisation has no `company`                                                                                                                |
| `POST /api/v1/session/forgot`                           | `{"who":str,"organisation"?:str\|null}`                                                                                  | 204, whether or not there is such an account. `who` is a name or an e-mail address. 409 when the server sends no e-mail; 429 after too many                                                                                                                               |
| `POST /api/v1/session/company`                          | `{"organisation"?:str\|null,"again"?:false}`                                                                             | `{"url"}` of the company's sign-in, and a cookie `harness_company_step`. `again` asks there who they are, for what needs a recent sign-in. 404 when none is set up; 503 when it doesn't answer                                                                            |
| `POST /api/v1/session/company/finish`                   | `{"organisation":str,"code","state","iss"?}`                                                                             | 204 or 202 as `POST /session`. 401 when it took too long or was started in another browser; 403 `forbidden` or `account_off` when it lets nobody in, and the message says why                                                                                             |
| `GET /api/v1/account`                                   |                                                                                                                          | `AccountView`: your own login                                                                                                                                                                                                                                             |
| `POST /api/v1/account/password`                         | `{"current","new"}`                                                                                                      | 204 and a new `harness_session`. Every other session of yours ends; 401 `wrong_password`                                                                                                                                                                                  |
| `GET /api/v1/account/sessions`                          |                                                                                                                          | `{"sessions":[OwnSession]}`: where you are signed in                                                                                                                                                                                                                      |
| `DELETE /api/v1/account/sessions`                       |                                                                                                                          | `{"ended":int}`: all but the one that asks                                                                                                                                                                                                                                |
| `DELETE /api/v1/account/sessions/{session_id}`          |                                                                                                                          | 204; 404 when it isn't yours or has ended                                                                                                                                                                                                                                 |
| `POST /api/v1/account/two-step`                         |                                                                                                                          | `{"secret","uri"}` for the authenticator app. It counts after the next call                                                                                                                                                                                               |
| `POST /api/v1/account/two-step/confirm`                 | `{"code"}`                                                                                                               | `{"recovery_codes":[str]}`, ten, shown this once. Your other sessions end                                                                                                                                                                                                 |
| `DELETE /api/v1/account/two-step`                       |                                                                                                                          | 204, off                                                                                                                                                                                                                                                                  |
| `POST /api/v1/account/recovery-codes`                   |                                                                                                                          | `{"recovery_codes":[str]}` in place of the old ones                                                                                                                                                                                                                       |
| `POST /api/v1/account/export`                           | `{}`                                                                                                                     | a ZIP file with the caller's own data. Needs a recent login                                                                                                                                                                                                               |
| `POST /api/v1/account/close`                            | `{"name"}`                                                                                                               | 204, cookie cleared. `name` is your own, typed to be sure. Needs a recent login. 409 for the last admin, for the owner, and while a backtest or research run of yours is at work                                                                                          |
| `GET /api/v1/permissions`                               |                                                                                                                          | `{"permissions":[{"key","area","label","roles":[Role],"recent_login":bool}]}`: what each role may do                                                                                                                                                                      |
| `GET /api/v1/users`                                     |                                                                                                                          | `{"users":[User]}`                                                                                                                                                                                                                                                        |
| `POST /api/v1/users`                                    | `{"name","role":Role,"password","temporary"?:true,"email"?}`                                                             | 201 `User`; 409 when the name is taken                                                                                                                                                                                                                                    |
| `PATCH /api/v1/users/{name}`                            | `{"role"?,"password"?,"temporary"?:true,"disabled"?,"email"?:str\|null}`                                                 | `User`. A new password or `disabled: true` signs them out                                                                                                                                                                                                                 |
| `DELETE /api/v1/users/{name}`                           |                                                                                                                          | 204, and they are signed out                                                                                                                                                                                                                                              |
| `DELETE /api/v1/users/{name}/sessions`                  |                                                                                                                          | 204: signed out everywhere                                                                                                                                                                                                                                                |
| `DELETE /api/v1/users/{name}/two-step`                  |                                                                                                                          | `User`: two-step sign-in off, for a lost phone, and signed out                                                                                                                                                                                                            |
| `GET /api/v1/invitations`                               |                                                                                                                          | `{"invitations":[{"id","role":Role\|null,"user":str\|null,"email":str\|null,"created_at","expires_at"}]}`: the links that still work. `user` is set on one for a new password                                                                                             |
| `POST /api/v1/invitations`                              | `{"role":Role,"email"?}`                                                                                                 | 201 `{"id","secret":str\|null,"expires_at","sent_to":str\|null,"mail_failed":bool}`: a link for one new person. The secret is shown this once, and is null when the link went to `sent_to` by e-mail                                                                      |
| `DELETE /api/v1/invitations/{id}`                       |                                                                                                                          | 204: the link stops working                                                                                                                                                                                                                                               |
| `POST /api/v1/users/{name}/link`                        |                                                                                                                          | 201 as above: a link with which they choose a new password. An earlier one stops working                                                                                                                                                                                  |
| `POST /api/v1/join/look`                                | `{"secret"}`                                                                                                             | `Offer = {"organisation":{"slug","name"},"role":Role\|null,"user":str\|null}`; 404 when the link doesn't work any more. No sign-in needed                                                                                                                                 |
| `POST /api/v1/join`                                     | `{"secret","name"?,"password"}`                                                                                          | `Offer`. Makes the account, or sets the new password of `user`. Then sign in. 409 when the name is taken, and the link still works                                                                                                                                        |
| `GET /api/v1/company-sign-in`                           |                                                                                                                          | admin: `{"available":bool,"redirect_uri":str\|null,"settings":CompanyLogin\|null}`                                                                                                                                                                                        |
| `POST /api/v1/company-sign-in`                          | `{"issuer","client_id","client_secret"?,"label"?,"domains"?:[str],"new_role"?:"viewer"\|"trader"\|null,"enabled"?:true}` | admin with a recent login: as above. Asks the provider first; 422 when it doesn't fit. Without `client_secret` the saved one stays, unless the issuer or the client id changed                                                                                            |
| `DELETE /api/v1/company-sign-in`                        |                                                                                                                          | admin with a recent login: 204                                                                                                                                                                                                                                            |
| `GET /api/v1/platform/organisations`                    |                                                                                                                          | operator: `{"organisations":[Customer],"why_no_more":str\|null}`                                                                                                                                                                                                          |
| `POST /api/v1/platform/organisations`                   | `{"slug","name"}`                                                                                                        | operator: 201 `Customer`; 409 when there may be no more, with the reason, or the slug is taken                                                                                                                                                                            |
| `PATCH /api/v1/platform/organisations/{slug}`           | `{"name"?,"suspended"?,"closed"?}`                                                                                       | operator: `Customer`. A suspended one can't sign in or trade, and nothing of it is deleted. A closed one is suspended too, and may be deleted after `CLOSED_DATA_DAYS`                                                                                                    |
| `POST /api/v1/platform/organisations/{slug}/invitation` |                                                                                                                          | operator: 201, a link for an admin of it                                                                                                                                                                                                                                  |
| `GET /api/v1/platform/organisations/{slug}/plan`        |                                                                                                                          | operator: the `BillingView` of that customer: its plan, limits and counts                                                                                                                                                                                                 |
| `PUT /api/v1/platform/organisations/{slug}/plan`        | `{"plan"?:PlanKey,"limits"?:{Meter:int\|null}}`                                                                          | operator, login under 5 minutes old: `BillingView`. See [Plans and usage](#plans-and-usage)                                                                                                                                                                               |
| `GET /api/v1/platform/activity?before=`                 |                                                                                                                          | operator: `{"entries":[{"seq","at","actor","action","organisation"}],"next"}`: what was done to the organisations as such                                                                                                                                                 |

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

- **viewer** reads: every GET but `/users` and `/billing`, and `POST /tools/{name}` for the tools in `VIEWER_TOOLS` (`harness_api/auth/roles.py`).
- **trader** also writes: orders, drafts, stopping trading, chat, every other tool and backtests. A new tool needs a trader until it is
  added to that list, which holds none that changes or starts something or costs model money. Scripts with the token are traders.
- **admin** also changes limits, sets trading back to `ACTIVE`, manages users and chooses the plan.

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
- Trading is shared within an organisation: everyone there sees its one paper account, its orders and the audit log.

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
  So does every WebSocket handshake, with or without a cookie, unless it brings the token.
- Changing limits or users, and allowing more trading, need a person whose login is under 5 minutes old
  (403 `fresh_login_required`). Tokens can't.

## Data and closing an account

Both exports are ZIP files of JSON lists with a `README.txt`. They are POSTs, because each one goes to the activity log
(`account.export`, `data.export`). One is made at a time for each
organisation; another gets 429.

- No file holds a password hash, an authenticator secret, a recovery code or a session key.
- Your own: login, sessions, watchlist, workspace, layouts, shared layouts, chats, backtests, research, order drafts and what the activity log says about you.
- The organisation, for its admin: users, the paper account, its activity log with every hash and its newest entry, shared layouts, forecasts, models, news and
  alerts. Chats, backtests, research and drafts are private to whoever made them, so for them it only has counts. Prices are left out.
  It is a copy to read, and can't be loaded back.
- Closing deletes the login, sessions, watchlist, workspace, layouts, chats, backtests, research and drafts at once. Paper orders, alerts
  and shared layouts stay, because they are shared. **The activity log is not touched**: it gets one more entry, `account.close`, and `verify` still passes.
- When an admin removes a user, their chats, backtests, research and drafts stay in the database and nobody can open them.

Both hold only the caller's organisation, and the public news, models and forecasts. `tenancy` picks the rows, as for every other query.

## Plans and usage

For an admin, about their own organisation: each has a plan and counts of its own. No price is set and nothing is ever charged: `price` is null until the owner of the product chooses one, and the
screen says "Price not set". No call takes a card.

| Method and path             | Body              | Returns                                                                                                                                                     |
| --------------------------- | ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/v1/billing`       |                   | `BillingView`                                                                                                                                               |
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

## Orders from chat: a draft, then a person confirms

The chat tool is `draft_paper_order`. It checks the order and changes nothing. Its result data is
`{"draft":{"id","ticket":OrderTicket,"estimated_value","estimated_charges","draft_hash","expires_at"}}`. The UI
shows a card with Confirm and Dismiss. No tool can confirm.

`POST /api/v1/paper/drafts/{id}/confirm` with `{"draft_hash":str}` places the order once and returns `OrderView`;
confirming again returns the same order. `draft_hash` is the one from the draft that the person saw. It covers the
account, symbol, side, quantity, order type and prices.

- Only a person can confirm: a login with trader rights, or this machine while no login is set up. The token gets 403.
- 409 `draft_changed` when the saved order is not the one that was shown. This press placed nothing.
- 404 unknown or someone else's, 410 `draft_expired` (after 5 minutes, `DRAFT_MINUTES`) or `draft_dismissed`, 422 without a `draft_hash`.
- The risk limits are checked again. A refused order comes back with status `REJECTED` and its `reason`.

A `client_order_id` of your own can't start with `draft-`. `POST /api/v1/paper/orders` stays for the order ticket, where the press is the confirmation.

## Core process (internal, port 8001)

`python -m harness_api.core`, one process for the paper accounts of all organisations, on PostgreSQL only. It holds a row in
`account_leases` for each account and fences every write with its token. A second one waits.

Each account has its own queue, limits and recovery. An order goes to the account of the sender's organisation, which the API
takes from the session. A new organisation's account opens within a few seconds, and until then, or while the organisation is
suspended, its commands get 503 `not_writer`. A stop in the app stops one account; `scripts/halt.sh` and the halt file stop all.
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

| `command.type`    | Fields                            | Reply                                                                                      |
| ----------------- | --------------------------------- | ------------------------------------------------------------------------------------------ |
| `PlaceOrder`      | `ticket` (an `OrderTicket`)       | `OrderView`                                                                                |
| `CancelOrder`     | `order_id`                        | `OrderView`                                                                                |
| `SetTradingState` | `state`, `reason`                 | `AccountSnapshot`. Allowing more needs a person who just logged in, and `ACTIVE` an admin  |
| `SetLimits`       | `limits` (`RiskLimits`), `reason` | `RiskLimits`. Needs an admin who just logged in                                            |
| `ConfirmDraft`    | `draft_id`, `draft_hash`          | `OrderView`. A second one returns the same order                                           |
| `Refresh`         |                                   | `AccountSnapshot`. `core` sends it to itself every 5 seconds, to book what new prices fill |

Commands run one at a time, in the order they arrive. Errors use the API's shape; `not_writer`
(503) means this process doesn't own the account and nothing was changed. While PostgreSQL can't
be reached, every command gets 503 `unavailable`.

The account, the order's events, fills, ledger entries, positions and outgoing events are one
transaction. With `REDIS_URL`, `core` then publishes the events on the topic `orders`
(`docs/events/README.md`). While Redis is away they wait in the table `outbox`.

Every start checks the account first: cash and holdings are worked out again from the fills and
compared with what is stored, and every held stock needs a price within 30 seconds. If that passes,
trading goes on in its earlier state. If not, the account is `HALTED` with the reason,
`reconciliation_differences_total` rises by the number of differences, and each one is logged with
the expected and the stored value. Going back to `ACTIVE` is refused with 409 until the books agree.

An order that was on its way when `core` stopped is never sent again. It ends `REJECTED` with
`reason_code` `NOT_SENT`, or with the outcome that the execution adapter knows.

## `apps/web` (React, Vite, shadcn/ui; dev port 3100)

In development Vite proxies `/api` to `http://localhost:8000`. In production FastAPI serves the built files from the same origin.
The browser calls `/api/v1/*` with `credentials: "include"` and holds no secret.

Screens with an address of their own: `/account/...`, `/start` (first steps), `/help` and `/help/<topic>`, `/status`, and
`/legal/risk`, `/legal/terms` and `/legal/privacy`, which open without a sign-in. The three notices are drafts for a lawyer:
what only the company can say stands in square brackets.

## Research agents (`packages/research`)

Tools: `start_research {symbol, question}`, `get_research_report {run_id}`, `list_research_runs {limit}`,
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
it shows what the company told the exchange, not that it is true. A run is `queued`, `running`, `done`, `failed`
or `cancelled`.

The API runs queued research itself. Where `python -m harness_api.worker` runs, set `RESEARCH_IN_API=false`, as
`compose.yaml` and `scripts/dev.sh` do.

## Background processes (internal)

`python -m harness_api.market` (port 8002), `.core` (8001) and `.worker` (8003). SIGTERM ends each one, and the API,
within 30 seconds with exit code 0. `market` and `core` never import an AI client.

`market` sends live prices on the Redis channel `harness:quotes`. Read them with `QuoteReader` from
`harness_api.market.channel`: `reader.hub.latest` has the newest price of each stock, and `reader.current` is false when
`market` or Redis is gone. `reader.quality()` also knows which prices are old, and `reader.builder` holds the one-minute
bars made from the prices heard. Nothing queues, so a price can be skipped. Orders, fills and bars never go this way.

`worker` asks WorldMonitor for news every five minutes, as the job `collect_events:<time>`, and stores what is new with
the stocks it bears on. The API stores new events too when someone opens the news, so it also works without a worker.

| Method and path | Returns                                                                                                                                                                        |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /healthz`  | 200 `{"status":"ok"}`, process is up                                                                                                                                           |
| `GET /readyz`   | `{"ready": bool}`: 200 when it can do its job, else 503. `market` is ready while prices come in and go out, or when it has no feed to run. `core` is ready only after recovery |
| `GET /metrics`  | Prometheus text                                                                                                                                                                |
