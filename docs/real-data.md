# Real NSE and BSE data

How to replace the sample companies with real stocks: prices, splits and bonuses, names, sectors, then a check.

## The list of shares

Search reads its own list of every NSE and BSE share, apart from the prices. A stock without a stored price can still
be found and opened.

```bash
uv run --all-packages python -m harness_api.listings sync --dry-run   # counts and changes only
uv run --all-packages python -m harness_api.listings sync
uv run --all-packages python -m harness_api.listings sync --file NSE.json.gz --file BSE.json.gz
```

In Docker run it as `docker compose exec worker python -m harness_api.listings sync`. `--file` reads files that you
saved in a browser: Upstox's `NSE.json.gz` and `BSE.json.gz`, NSE's `EQUITY_L.csv` and `SME_EQUITY_L.csv`, or
`BSE_EQ_SCRIP_<date>.csv`. The integration `stock_list` syncs each weekday at 07:30 IST.

**No real list has been read yet.** The layouts follow the sources' documents. These are guesses to check on the
first real file, with `--dry-run`:

- Upstox's `exchange_token` is the BSE scrip code.
- The values of `instrument_type` for BSE and for the SME boards.
- The least a first load may hold: 1,500 NSE and 2,500 BSE shares. Later, a list 5% smaller than the last is refused.

## Terms: keep the app to yourself

None of these sources licenses what the app does. Keep it private to one person until the data is licensed.

- [NSE's terms](https://www.nseindia.in/static/nse-terms-of-use) ban automated collection, and use for simulation or
  virtual trading.
- [Upstox's policy](https://upstox.com/developer/api-documentation/api-usage-policy) bars showing its market data to
  other users. Private storage and paper trading are allowed.
- [Yahoo's terms](https://legal.yahoo.com/us/en/frontier/terms/otos/index.html) ban automated collection without its
  permission, and its [help page](https://help.yahoo.com/kb/finance-for-web/sln2310.html) bans redistribution.

## Optional: Yahoo for a stock with no price

The integration `yahoo_prices` is off until you tick its terms box. When it is on and the owner opens a stock with no
stored price, the chart shows Yahoo Finance's daily bars, labelled unofficial. One stock a request, cached for 15
minutes (in Redis, which also writes its cache to disk, when `REDIS_URL` is set), and nothing else in the app reads
them. It has not been tried against Yahoo. Leave `VIBE_TRADING_DATA_CACHE` unset, or the loader keeps files of its
own.

## Before you start

- **Read [NSE's terms of use](https://www.nseindia.com/static/nse-terms-of-use).** They limit automatic downloads and
  showing the prices to others. Until you have a licence, keep the app and its leads to yourself.
- The app collects the prices and the splits and bonuses from NSE itself, after you turn that on. The commands on this
  page download nothing: they read files that you saved from NSE's website in your browser.
- No real file has gone through these commands yet. They follow the layouts that other projects read. If a file is
  refused, the message names the column that is missing.

## 1. Collect the prices

Turn on *NSE daily prices* in Admin > Integrations and load about a year of past days in the Data panel. Each evening
after that the worker adds the new session, and the splits and bonuses that NSE lists. See `infra/README.md`.

## 2. Add the names

The price files hold no company name, and without the names an exchange-traded fund can't be told from a company. From
[All reports](https://www.nseindia.com/all-reports) save:

| File | Looks like | What it gives |
|---|---|---|
| Security file | `NSE_CM_security_23122026.csv.gz` | Names, ISINs, tick and lot sizes |
| Price bands | `sec_list.csv` | Circuit bands |

Sectors are in neither. Make a CSV with the columns `Symbol` and `Industry` for the stocks you care about. NSE's index
lists have both columns, but the terms of niftyindices.com don't allow copying them without written permission.

`MARKET_DATA_DIR` is the folder that the app reads, `data/market` unless you set it.

```bash
load="uv run --all-packages python -m harness_market.real_data --folder data/market"

$load names --securities ~/nse/NSE_CM_security_23122026.csv.gz --bands ~/nse/sec_list.csv \
  --day 2026-12-23 --sectors ~/nse/sectors.csv    # --sectors is optional
```

With Docker the folder is already set. Hand the files to the container:

```bash
docker compose run --rm --volume "$HOME/nse:/files:ro" api \
  python -m harness_market.real_data names --securities /files/NSE_CM_security_23122026.csv.gz \
  --bands /files/sec_list.csv --day 2026-12-23
```

The running app sees a new list by itself. `INSTRUMENTS_FILE` may name `instruments.csv` in the same folder: paper
orders then follow each stock's tick size, lot size and price band, from the day you gave as `--day`.

## 3. Check

```bash
$load check
```

It ends with an error code when it finds a problem, and names each one:

| It says | What to do |
|---|---|
| Days with no price file | Load that day in the Data panel |
| Gaps in a stock's prices | The stock was suspended, did not trade, or was outside the EQ series, the only one the app reads. Nothing to load |
| Jumps that no loaded split or bonus explains | A close moved more than 20%. Look for a split, bonus or demerger on that day. Real news can do this too |
| No name | Load a newer security file |
| No sector | Add it to your CSV. This does not count as a problem |
| No price on the last day | Delisted, renamed, suspended or moved out of EQ. The app leaves these out of its lists |
| Years without a holiday list | Missing days of that year can't be seen |

Not caught: a bonus smaller than 1 for 4, because it moves the price less than 20%. Dividends and rights issues are not
adjusted for. After a renaming, the old prices stay under the old symbol.

A split or bonus that the app could not read goes into `actions/NSE.csv` in the same folder, one line each. A ratio of 5
says that 1 share became 5, and a bonus of 1 for 1 is a ratio of 2.

```csv
symbol,ex_date,action_type,ratio,amount
ALPHA,2026-12-23,split,5,0
ALPHA,2026-12-23,bonus,2,0
```

To go back to the sample companies, set `MARKET_PROVIDER=synthetic`. The loaded files stay.
