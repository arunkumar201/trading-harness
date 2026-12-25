# Which provider for real prices

**Status: waiting for the owner's choice.** Nothing is bought and no account is opened.
The facts below were read on 25 December 2026 from each provider's own pages. "Not read" means the page
could not be fetched or did not say. Read the linked page before you rely on a line.

## Suggested choice

**Upstox, for private use.** Its standard plan costs ₹0 a month, its
[usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/) allows storing prices and
paper trading for your own use, and its
[Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/) can only read, so it
cannot place an order. The same policy says that nobody else may see the prices. Showing them to other
people needs a licence, whichever provider you choose.

## The four side by side

| | Upstox | Dhan | Zerodha (Kite Connect) | TrueData |
|---|---|---|---|---|
| Data price a month | ₹0; a paid Plus plan adds capacity, price not read | Not read ("free of cost" is said of trading only) | ₹500 | API price not read; access needs a separate approval |
| NSE and BSE | Equity and indices of both | NSE, BSE and MCX named | Cash and derivatives of both named in the trading terms | NSE and BSE equity and indices, F&O, MCX |
| Live prices | WebSocket, Protobuf | WebSocket | WebSocket | WebSocket |
| Delay | Not read | Not read | Not read | Free tier 15 minutes late; paid not read |
| Instruments, connections | Standard: 2 connections; up to 5,000 keys for last price, 2,000 in full | Not read | Not read | Not read |
| Past prices | Minutes and hours from January 2022, days from January 2000 | Offered, depth not read | Offered, depth not read | 1 and 5 minute and daily, depth not read |
| REST limits | 50 a second, 500 a minute, 2,000 in 30 minutes | Not read | Not read | Not read |
| Splits and bonuses | A separate Corporate Actions API; whether candles are adjusted is not said | Not read | Not read | A separate API; whether history is adjusted is not said |
| Sign-in | Analytics Token lasts 1 year, read only | Client id and access token; lifetime not read | Not read | Not read |

## Terms on storing and showing prices

- **Upstox** ([usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/)): storing and
  paper trading are allowed "For your own private use only". Showing market data to other users is
  "Not allowed, whether the platform is free or paid".
- **Zerodha** ([terms](https://zerodha.com/terms-and-conditions/), 6.2): real-time prices are to be used
  "only for the purpose of using the platform and activities that can be undertaken on our platforms". Paper
  trading outside it is not named. Kite Connect's own developer pages refused the fetch.
- **Dhan** ([terms](https://dhan.co/terms/)): nothing on API data was found. The DhanHQ terms PDF was not read.
- **TrueData** ([market data API](https://www.truedata.in/products/marketdataapi)): one subscriber's own use,
  not to be shown to third parties. Its sign-up form offers "Virtual Trading/Paper Trading" as a purpose,
  while a machine summary of its terms says it gives no data for virtual trading. Ask them before relying on
  either.
- **NSE** ([data policy](https://www.nseindia.com/nse-data-policy)): **not read**, the page did not answer.
  Read NSE's terms yourself first. They may bar use for virtual trading; this is not verified.

## Other pages read

[Upstox rate limits](https://upstox.com/developer/api-documentation/rate-limiting/),
[Upstox live feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/) (gives lower
limits when several modes are used at once), [Dhan API](https://docs.dhanhq.co/api/v2/),
[Zerodha API products](https://zerodha.com/products/api/), [TrueData prices](https://www.truedata.in/price).

## What follows

One adapter for the chosen provider (#114; with Upstox it is also #327). It must pass `check_tick_source` in
`harness_market.testing`, never log its key, and make no order call.
