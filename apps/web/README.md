# Trading workspace (web)

React, Vite, TypeScript, Tailwind and shadcn/ui. One screen with a watchlist, a chart, a screener,
paper trading and how it performed, risk limits, alerts, news, backtests, research reports, an audit log, the state of the data and a chat
beside them. Paper trading only: nothing here can reach a broker.

## Run it

```bash
pnpm install
cp .env.example .env.local
pnpm dev            # http://localhost:3100
```

It uses the FastAPI backend at `HARNESS_API_URL`, so start that too: `scripts/dev.sh` in the repo root
runs both. With `VITE_DATA_SOURCE=sample` it needs no backend: a simulated market runs in the browser and
every panel says so. It never switches from one to the other by itself, so sample prices can't pass for
real ones.

When the backend has `HARNESS_PASSWORD` set, the page asks for the password first. The backend answers
with an httpOnly cookie, so neither the password nor a token is ever kept where the page can read it.
Calls send that cookie, which needs the page and the API on one origin: Vite's proxy does that in
development. For a backend that has only `HARNESS_API_TOKEN`, set the same variable for the Vite server,
which then adds it to each call.

`pnpm check` runs the format check, lint, types, unit tests and the build. `pnpm test:e2e` runs the
browser tests (`CHROMIUM_PATH` points it at a browser you already have, `E2E_PORT` moves the sample
app off port 3100). There are two sets:

- `tests/workspace.spec.ts` drives the web app alone, on its sample data.
- `tests/stack/` drives it as the backend serves it: every screen, the main path from sign-in to a
  fill, and the failures. Each test starts its own backend with its own database, on a free port and
  with no key. It needs the Python environment from `scripts/setup.sh`. `server.py` there holds the
  prices on a fixed day until a test closes the next one.

## Where things are

```
src/
  api/            types, the HarnessApi interface, query hooks
    http/         the adapter that talks to FastAPI
    sample/       the simulated market and paper account
  live/           live prices outside React: one stream, one store, a hook per value
  workspace/      sections, top bar, search box, shortcuts, saved preferences and layouts
  features/       one folder per panel; panels never import each other
  components/     shared pieces; components/ui is shadcn/ui, copied in
  lib/            formatting, order words and indicators, no React
  vendor/         code copied from other projects, each with its license and commit
tests/            browser tests against the production build
```

## Roles and the admin screen

The top bar shows who is signed in and their role. A viewer reads; a trader also trades, stops trading,
and uses the chat, backtests and research; an admin also allows trading again and has the Admin panel, with users
and risk limits. The sample has no roles, so nothing is off there. Its Admin panel only shows the roles and the fixed limits.

The way in is `features/auth`, and `features/account` is the person's own login, the users and what each role
can do. `app/app.tsx` picks the screen from `GET /session`, and the address follows it:

| Address                                                             | Screen                                                                                         |
| ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `/sign-in?next=/account`                                            | Password, then the code of someone with two-step sign-in. `next` is only followed on this site |
| `/setup`                                                            | The first admin, while there is no user. "Not now" is kept in this browser                     |
| `/account`, `/account/sessions`, `/account/users`, `/account/roles` | The account pages                                                                              |
| `/account/brokers`                                                  | A person's own brokers, to read only                                                           |
| `/account/assistants`                                               | Keys with which a person's own assistant reads over MCP                                        |
| `/`                                                                 | The workspace                                                                                  |

A temporary password, or two-step sign-in that the backend asks for, shows its own screen and nothing else until
it is done. Calls made while nobody has touched the page for a minute carry `X-User-Idle`, so that a screen that
refreshes by itself doesn't stay signed in. `features/session/session-guard.tsx` warns a minute before that end.

Changing users, limits or two-step sign-in needs a sign-in from the last few minutes. When it is older the panel asks for
the password again and keeps what was typed. Passwords and codes stay in their fields: never put one in React
state, a query or mutation, storage or a log.

## When prices stop

- `live/feed.ts` looks at the clock once a second. When the stream is open but no watched price has
  changed for 4 seconds, the top bar says "Prices stopped" and every price shows its age. The same
  ages show while the connection is down. It can't tell a broken feed from a closed market or from a
  list of quiet stocks, so it says so there too.
- While other prices move, one price is marked after 60 seconds, as in the market service. A real
  price counts from the exchange's time, a simulated one from its arrival.
- When prices come back after a lost connection, or after a minute of silence, the chart loads its bars
  again. The backend's bars fill the hole and replace the candles that were built here.

## News that isn't ours

The news panel is one list of three kinds: headlines, the stocks that headlines could touch, and what
companies told NSE. It covers every stock, the watchlist, the stock on the chart or a sector. All of that
text comes from outside, so it is shown as plain text. A link needs https, and a file of an announcement also has to be on `nseindia.com`. Links between headlines and stocks come from
rules written by hand, and the view always says so.

- The choice of stocks narrows all three kinds. Headlines alone can also be narrowed to a category and a
  severity. The backend filters the headlines. All filters are in the address, and this browser remembers
  the choice of stocks for an address without one.
- Each linked stock says which way, how strongly and why. A title, a source and a reason are outside
  text: put them in as text, inside `<bdi>`, and pass every link through `safeUrl`.
- The chart marks the bars with news about its stock, and the legend shows the titles. News from after
  hours stands on the next bar. If the news can't be loaded, only the marks are missing.

## Research reports

The research panel starts research on the stock on the chart, lists the runs and opens a report. Claims,
titles and quotes were written by strangers, or by a model that had read them. So they are plain text, a link
needs https and shows its host, and a claim that its sources don't prove is marked as an opinion.

## The assistant

`features/chat` is one chat in two sizes: the docked panel, and the full page at `/?view=assistant&chat=ID`. Both use
`use-chat.ts` and `thread.tsx`.

- A step of an answer is one line in plain words. Opened, it shows what was asked, the source and the raw data.
- Tables and charts (`cards/`) are drawn from the data of a tool, never from the words of an answer. A new one is a `case` in
  `cards/index.tsx`. Data that doesn't fit its shape draws nothing.
- What an answer suggests to change waits on a card: an order draft (`draft-card.tsx`), an alert or a watchlist change
  (`proposal-card.tsx`). Only a press there makes the change.
- With no AI model the backend answers plain questions by fixed rules, and the page says that no model is connected.

## Goals

`features/goals` is what the assistant looks at by itself, each day or week (`/?view=goals`). The worker of the backend
makes the runs, and the sample makes what was due when somebody opens the page. A report is drawn as an answer of the chat,
with the same steps and cards, so a suggested alert waits for a press there too.

## The address

The address of the page holds the view, so a reload or a link that someone pastes shows the same. It uses
[nuqs](https://github.com/47ng/nuqs), and every value is checked: a wrong one counts as missing.

| In the address                                                                     | Holds                                                               |
| ---------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| `symbol`                                                                           | the stock on the chart, if this market has it                       |
| `interval`                                                                         | the chart's bars                                                    |
| `left`, `dock`, `right`                                                            | the open tabs of a wide window                                      |
| `hide`                                                                             | the hidden sections of a wide window                                |
| `movers`                                                                           | gainers and losers, or sectors                                      |
| `panel`                                                                            | the open panel of a narrow window                                   |
| `news`, `news_category`, `news_severity`, `news_stocks`                            | the news view and its filters                                       |
| `screen_exchange`, `screen_text`, `screen_sector`, `screen_presets`, `screen_sort` | the screener's filters and order                                    |
| `ai`, `ai_horizon`, `ai_experimental`                                              | the AI view: one stock or rankings, sessions ahead, models on trial |
| `portfolio`, `orders`                                                              | the view inside Positions, and which orders show                    |
| `view=assistant`                                                                   | the assistant with the whole window                                 |
| `view=goals`, `goal`, `report`                                                     | the goals with the whole window, the open goal and its open report  |
| `chat`                                                                             | the open chat, in the panel and on the full page                    |
| `backtest`, `research`                                                             | the open runs. For one that is gone the newest shows                |
| `activity`, `activity_details`                                                     | the kind of activity in the log, and its technical details          |

- Never put a secret, a draft, an order's numbers or the words of a chat in it. The id of a chat may stand there, because
  the backend opens a chat only for whoever wrote it. Addresses end up in histories and logs.
- Back and Forward step through stocks, tabs and news views. Anything else replaces the entry.
- `workspace/use-url-sync.ts` keeps the shared part and the stores the same. The address wins over what this
  browser remembers. A panel's own filters are read from it directly, in the `url-params.ts` of that panel.
- A tab that the person's role doesn't have shows the first one instead.
- `dock=risk` and `dock=performance` from old links open those views of Positions, and `dock=predictions` opens the AI view.

## The workspace

From top to bottom: the top bar, the account strip, a bar while trading is stopped or only sells are allowed, and the
sections. The first three always show, also over the assistant, and nobody can hide them. The market summary is a section.

- `workspace/sections.ts` says which sections there are and how they are hidden, moved and read back. It has no React.
  `section-view.tsx` draws one, and `desktop-layout.tsx` puts them in up to three columns that can be resized.
- People arrange them with the menu on a section or under Customize, which also sets the tabs under the chart, the
  density and the theme. Asking for a panel in a hidden section brings the section back.
- A new section needs its id and title in `sections.ts` and its view in `section-view.tsx`. A new panel needs an entry in
  `panels.tsx`, and a place in `DOCK_TABS` (or one of the other lists) and in `narrow-layout.tsx`.
- A list or table takes the height of its rows from `--row`, or from `useRowHeight` when it draws only what fits.
- Under 1024 px there are no sections: five places and More at the foot of the screen, with one panel at a time.
- Dark is the usual theme. Someone who chose another one keeps it.

## Layouts, drawings and keys

- A layout (`workspace/layouts`) is JSON with a `version`: which sections show, where and how
  large, the open tabs and how the chart looks. It holds no stock, watchlist or order. A panel that this version doesn't have is skipped
  with a notice. A layout from a newer `version` is refused.
- Drawings (`features/chart/drawings`) are kept by symbol with time and price, never pixels, so they stay
  in place at any zoom and on every timeframe. A trend line shows only where both its points are loaded.
- Layouts are kept by the backend for each login, so they are on every computer. Drawings stay in this
  browser. A layout can also be downloaded as a file and added elsewhere.
- <kbd>Ctrl K</kbd> finds stocks, panels, layouts and chart actions. <kbd>B</kbd> and <kbd>S</kbd> on the
  chart or a watchlist row fill in the ticket. No key and no entry of the search box may send an order:
  that takes Review, and then a second press. `workspace/shortcuts.ts` has the other keys, and <kbd>?</kbd> lists them.
  The search box also understands `buy TCS 10` or `alert TCS above 4200`, and fills in the form.
  `workspace/one-press.test.tsx` checks it.

## NSE and BSE

The two listings of a company are two stocks, with their own prices, orders and positions. An NSE stock
is named `RELIANCE` and a BSE one `BSE:RELIANCE`. Only `lib/instrument.ts` knows that. Show a stock with
`<SymbolName>`, and use `labelOf` in sentences and labels. In sample mode every company is on both.

## Rules for changes

1. A panel gets data from `api/queries.ts`, or `api/tool-queries.ts` and `api/research-queries.ts` for what the backend offers only
   as a tool, and live prices from `live/hooks.ts`. It never calls `fetch`.
   A change of the backend contract stays inside `api/http`.
2. Live prices never go into React state, context or the query cache. Show one with `<LivePrice>` or
   `useQuoteValue(symbol, select)` in the smallest component that needs it, so a tick redraws one cell
   and not the table. Call `useWatchSymbols` for the symbols a panel shows.
3. Panels talk through `workspace/preferences.ts` (what is selected) and `useIntents` (fill the ticket,
   ask the chat, open a backtest).
   Put `<PriceMarks>` beside every live price. It says in words when a price is old, suspect or
   simulated, so that a frozen number can't pass for a current one.
4. Anything with `synthetic: true` shows a `<SampleBadge>`.
5. Every panel has a loading, an empty and an error state, and fills the space it is given
   (`h-full min-h-0`, its own scrolling). It must work from 280px wide.
6. Numbers and dates go through `lib/format.ts`. Colour is never the only sign of gain or loss.
7. Everything works from the keyboard and has a name a screen reader can say.
8. Tests check what a person sees and does. `src/test/render.tsx` has `renderPanel` with a fake backend.
9. An action that needs a role asks `useRefusal` in `api/roles.ts`, and is off with that reason beside
   it. This only keeps the screen honest: the backend checks every call.
10. The chat never places an order, sets an alert or changes the watchlist. It drafts one, and only a press on the card's Confirm button calls
    `confirmDraft`. Nothing else may call it.
11. "Stop trading" stops with one press, and Ctrl+Shift+Backspace does the same from anywhere in the
    workspace, also while the account doesn't load. Put no question in front of it, and use that
    shortcut for nothing else. The question comes on the way back to active.

## What the backend doesn't have yet

The adapter in `api/http` uses these when they exist and falls back until then. The shapes are in
`api/http` and its tests.

| Endpoint                                       | Until it exists                                           |
| ---------------------------------------------- | --------------------------------------------------------- |
| `GET /api/v1/market/stream`                    | prices are the last daily close, marked as delayed        |
| `GET /api/v1/market/bars/{symbol}?interval=5m` | intraday charts say they aren't available                 |
| `/api/v1/session`                              | no sign-in screen, see Run it                             |
| `POST /api/v1/paper/drafts/{id}/confirm`       | nothing to confirm: older backends place orders from chat |
| `BSE:` in a symbol                             | only NSE stocks work with the backend                     |
| alerts                                         | kept in this browser, checked only while the page is open |

Predictions, alerts and research are tools without endpoints of their own. They run through
`POST /api/v1/tools/{name}`, and their shapes are in `api/http/tool-shapes.ts` and `api/http/analyst-shapes.ts`.
A viewer may run only the tools that read: see `VIEWER_TOOLS` in the backend.

- When `GET /api/v1/services` lists `list_alerts`, the backend keeps the alerts. The panel then also
  uses `create_alert`, `set_alert_enabled`, `delete_alert`, `list_notifications` and
  `mark_notifications_read`. Until then alerts stay in this browser.

## Copied code

- `src/components/ui`: [shadcn/ui](https://github.com/shadcn-ui/ui), MIT.
- `src/vendor/vibe-trading`: monthly returns and drawdowns from
  [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading), MIT.
- The chart is TradingView's [Lightweight Charts](https://github.com/tradingview/lightweight-charts),
  Apache-2.0. Its license asks for a link to TradingView on the page, so keep `attributionLogo` on.
