# Broker connectors

`packages/harness/src/harness/brokers/` is the one library of broker connectors. For each broker it has two separate things:

- A `Broker` reads: holdings, positions and cash. The chat, goals and the MCP server get this one. Its connection refuses every
  address that could change something.
- A `Trader` places and cancels orders. Only `harness_api/broker_orders.py` gets it, where a person confirms each order.

Everything outside this app is off until an operator turns it on.

## Turn it on

1. Set `BROKER_TOKENS_SECRET` in `.env` (32 characters or more). It seals people's broker keys and logins. If it is lost or
   changed, everyone saves their keys again. `scripts/setup.sh` makes one.
2. Restart, then turn on the broker under Integrations. Turning it off hides it at once and nothing is sent to it, not even a
   cancel, so cancel what is open first.
3. To allow orders, set `BROKER_ORDERS` and restart:

| `BROKER_ORDERS` | What may be sent |
|---|---|
| `off` (or empty) | No order |
| `demo` | Orders to a broker's own demo account: `alpaca-paper`, `dhan-sandbox` |
| `live` | Also orders to real accounts, with real money |

`BROKER_MAX_ORDER_USD` (1000 when empty) is the most that one order in US dollars may be worth. Orders in rupees have the risk
limits of the organisation, under Risk. Start with `demo`.

## Connect an account

Under the API, a person saves their keys (`PUT /brokers/{broker}/keys`), begins the login (`/connect`) and finishes it
(`/callback`). To check keys from a shell first, without this app's server: `scripts/broker-check.py`.

| Broker | What to copy | The login |
|---|---|---|
| `alpaca-paper` (demo) | API key ID and secret of an Alpaca paper account | None. The keys work until they are deleted at Alpaca |
| `alpaca` | The same of a live account | As above |
| `dhan-sandbox` (demo) | Client ID and access token from Dhan's developer site | None. Paste a new token when it runs out |
| `dhan` | Client ID and access token, made on Dhan's site under Trading & Data APIs | None. A token lasts 24 hours |
| `zerodha` | API key and secret of a Kite Connect app | Zerodha's page, each day. It ends at 06:00 India time |
| `groww` | API key and secret of its paid Trade API | None here. Approve the key on Groww's site each day; it ends at 06:00 |
| `upstox` | API key, secret and redirect URL of an app from its developer page | Upstox's page, each day. It ends at 03:30 |

- Zerodha and Upstox send the person back to the redirect URL that their app at the broker names, with `state` and a code in it.
  The web app has no page that takes them yet, so for now both go to `/callback` by hand.
- Indian brokers may take orders only from an IP address that was registered with them. Register the server's.

## What happens to an order

`draft`, then `sending`, then `open`, and in the end `filled`, `cancelled` or `rejected`. When no clear answer comes back it is
`unknown`: the app looks it up at the broker and never sends it again. Look at the broker yourself before you order anew.

The kill switch stops new orders here too, and cancelling still works. It does not cancel what a broker has already.

Shares bought today can't be sold here before the broker lists them as held, and the broker's charges are not in the check of
the cash.

## Add one

1. Write its module with a `connectors(client, clock)` that returns its brokers and its traders, and list it in `real_connectors`.
2. Name its ids in `SWITCH_OF` (`harness_api/integrations/broker.py`) and add its file in `integrations/catalogue/`.
3. Test it with `harness.brokers.testing.assert_broker_contract`.

The connect screen, the chat tool `get_broker_holdings`, goals and the MCP server pick up what reads from there.

## Before customers use one

The broker allows a multi-customer app in writing. Read its API terms: some limit giving API keys to a third party's app.

## Not built yet, checked 24 December 2026

India: our own thin clients. Abroad: build on open source where its licence is MIT, BSD or Apache-2.0.

| Broker | What it would be | Before it can start |
|---|---|---|
| cTrader (forex demo) | Its Open API, demo host only | Spotware's approval of the app; counsel's view for residents of India |
| Interactive Brokers | `ib_async` (BSD) as a reference; their own web API | Their compliance approval, weeks long |

- Trial only: SnapTrade's SDK (MIT) reaches many brokers, but its paid service would hold customers' broker access.
- Needs the owner's decision: NautilusTrader (LGPL).
- Refused: OpenAlgo (AGPL), Lumibot (GPL), MetaTrader password bridges.
- MetaTrader has no web API for a server like this one, and its bridges need the account's password.

## India residents and forex

This is not legal advice. Residents may trade foreign exchange only through authorised persons, on NSE, BSE,
MSE or a platform the RBI authorised, and the Liberalised Remittance Scheme bars margin and forex trading
abroad. Never connect, link or recommend a platform on the RBI's Alert List (eToro, FOREX.com, IG,
MetaTrader 4 and 5 are on it) for a resident of India. Ask a person's country of residence before offering a
broker abroad, and get counsel's view before launch.

Sources and detail are in the research reports of 24 December 2026.
