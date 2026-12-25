# Which provider for real US share prices

Status: **not decided.** The owner chooses, signs and pays. Until then the app stays on made-up US shares.

Part of #266. Checked on 25 December 2026 from each provider's own pages. The pages were read as extracts,
some from copies a few days old, so check the quoted clause and the price on the live page before signing.
Nobody was contacted and no account was opened.

We need end-of-day prices, splits and dividends, and the right to **show them to our customers**. A personal
or internal-use plan does not give that right with any of the three.

## In short

| | Massive (was Polygon.io) | Tiingo | EODHD |
|---|---|---|---|
| Cheapest listed plan that may show prices | Stocks Business, USD 2,499 a month | Redistribution package, USD 250 a month (start-up) or 500 (enterprise) | None stated. Enterprise is USD 2,499 a month |
| Clause that allows it | Yes, in the public terms | Yes, but only after they give permission | **Not found** |
| Buy without talking to sales | Yes | No | No |
| End-of-day prices ready (New York time) | 20:15 the same day | About 17:30, corrections until 20:00 | Within 15 minutes of the close for NYSE and Nasdaq |
| Price history from | 2003 (OTC: 2021) | 1962 on the oldest pages, "30+" or "50+" years on others | 1962 for the oldest shares |
| Splits and dividends | Splits from 1978, dividends from 2000 | In the end-of-day data | Both, earliest cited 1970 |
| Delisted shares | Included | Partly: not where the ticker was used again | Included "as is", gaps possible |
| Request limits | Unlimited calls | Probably 80,000 an hour (row labels unreadable) | 1,000 a minute, 100,000 a day; Enterprise has no daily limit |

## Massive

- **Clause:** Businesses Terms of Service, section 2.2(b). We may use the data "to display it to Authorized
  Users or Edge Users within products, services, applications, and websites owned or licensed by Customer".
  <https://massive.com/legal/businesses-terms-of-service>
- **Limits that affect the build:** display only, so no price export and no public price API (6.1(d)); show
  any notice the source requires (6.1(g)); no AI training on the data without an order form, and we answer
  for any AI tool we send it to (6.1(j), 2.6); delete stored data when the plan ends (11.3); the plan renews
  by itself (11.1).
- **Exchange fees:** the plan is listed as "No Exchange Fees or Approvals".
- **Data:** daily bars are adjusted for splits, not dividends. Renamed tickers are not joined; we would do it.
- **Not confirmed:** that "no exchange fees" covers showing end-of-day prices to customers; whether visitors
  who are not signed in may see prices; the wording of the notice; the yearly price.

## Tiingo

- **Clause:** Terms of Use, section 7.3: "Redistribution is only available upon special request and
  permission, and comes with additional fees." <https://app.tiingo.com/tos/>
- **Limits that affect the build:** every screen with the data carries the linked credit "Data sourced by
  Tiingo" (7.3); sharing API data needs written consent (5.4); delete stored data when the plan ends unless a
  written agreement says otherwise (1.6(b)).
- **Exchange fees:** Tiingo says end users need no exchange licence, but says it about its real-time feed.
  No such statement was found for end-of-day prices.
- **Data:** raw and adjusted prices together. Because reused tickers are missing, a backtest on this data
  would lean towards companies that survived.
- **Not confirmed:** who counts as a start-up; the package's limits and any cap on customers; exchange fees
  for end-of-day display; whether customers may download prices; contract length.

## EODHD

- **Clause:** none found. The personal plan forbids "displaying" the data, and the pricing page says the
  USD 499 internal-use plan may not show it outside the company. Enterprise and custom plans come with a
  data services agreement whose text is not public. <https://eodhd.com/financial-apis/terms-conditions>,
  <https://eodhd.com/commercial-pricing>
- **Exchange fees:** not stated. EODHD says it reports commercial users to the exchanges.
- **Data:** open, high, low and close are raw. The adjusted close is worked out again for all of history
  after each split or dividend, so we would need to keep dated copies. Its pages disagree on whether the
  prices come from exchange feeds.
- **Not confirmed:** everything about display rights.

## What we suggest

1. Ask Tiingo first. It is by far the cheapest listed way to show prices. Get in writing: the price that
   applies to us, the permission itself, exchange fees for end-of-day display, and the delisted coverage.
2. Take Massive if a self-serve plan with the right written in public terms is worth about ten times more.
3. Leave EODHD out unless it sends an agreement that names the right to show prices.

Once chosen, the adapter goes in `packages/market/src/harness_market/providers/` and must pass the same test
kit as the Indian files. Without a key the app stays on made-up shares and says so.
