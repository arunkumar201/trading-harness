# Real NSE prices

How to replace the sample companies with real stocks: prices, splits and bonuses, names, sectors, then a check.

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
