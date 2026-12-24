# Broker connectors

`packages/harness/src/harness/brokers/` is the one library of broker connectors. A connector only reads.
Today every connector is a practice one: no code here reaches a real broker.

## Add one

1. Write a class that fits `Broker` (`brokers/__init__.py`) in its own module: `login_url`, `exchange`, `portfolio`, `logout`.
2. Add it to `all_brokers`.
3. Test it with `harness.brokers.testing.assert_broker_contract`.

The connect screen, the chat tool `get_broker_holdings`, goals and the MCP server pick it up from there.

## What a real one needs first

The owner changes the money rules in `standards.md` to allow reading a real broker, and the broker allows a
multi-customer app in writing. Never add a call that places, changes or cancels an order.

## Plan, checked 24 December 2026

India: build our own thin clients. Abroad: build on open source where its licence is MIT, BSD or Apache-2.0.

| Order | Broker | Code to build on | Before it can start |
|---|---|---|---|
| 1 | Zerodha | Our own, with `httpx` | Written permission; login ends daily at 06:00 India time |
| 2 | Dhan, then Fyers | Our own, with `httpx` | Their terms for third-party apps |
| 3 | Alpaca | `alpaca-py` (Apache-2.0), read calls only | Their approval for an app used by others |
| 4 | Interactive Brokers | `ib_async` (BSD) as a reference; their own web API | Their compliance approval, weeks long |

- Trial only: SnapTrade's SDK (MIT) reaches many brokers, but its paid service would hold customers' broker access.
- Needs the owner's decision: NautilusTrader (LGPL).
- Refused: OpenAlgo (AGPL), Lumibot (GPL), MetaTrader password bridges.

## India residents and forex

This is not legal advice. Residents may trade foreign exchange only through authorised persons, on NSE, BSE,
MSE or a platform the RBI authorised, and the Liberalised Remittance Scheme bars margin and forex trading
abroad. Never connect, link or recommend a platform on the RBI's Alert List (eToro, FOREX.com, IG,
MetaTrader 4 and 5 are on it) for a resident of India. Ask a person's country of residence before offering a
broker abroad, and get counsel's view before launch.

Sources and detail are in the research reports of 24 December 2026.
