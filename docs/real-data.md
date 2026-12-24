# Real NSE prices

How to replace the sample companies with real stocks: prices, names, sectors, splits and bonuses, then a check.

## Before you start

- **Read [NSE's terms of use](https://www.nseindia.com/static/nse-terms-of-use).** They limit automatic downloads and
  showing the prices to others. Until you have a licence, keep the app and its leads to yourself.
- **The commands on this page download nothing.** They read files that you saved from NSE's website in your browser.
- **Two things do download from NSE:** the `oq sync` command, and the worker each evening, when `MARKET_PROVIDER=bhavcopy`
  and `MARKET_SYNC` is not `false`. Leave both off unless you have read the terms and want them.
- No real file has gone through these commands yet. They follow the layouts that other projects read. If a file is
  refused, the message names the column that is missing.

## 1. Save the files

From [All reports](https://www.nseindia.com/all-reports) and the corporate actions page of nseindia.com. Names in the
menus may differ.

| File | Looks like | What it gives |
|---|---|---|
| Daily prices (bhavcopy), one per day | `BhavCopy_NSE_CM_0_0_0_20261223_F_0000.csv.zip` | Prices |
| Security file | `NSE_CM_security_23122026.csv.gz` | Names, tick and lot sizes |
| Price bands | `sec_list.csv` | Circuit bands |
| Corporate actions of the same period, as CSV | `CF-CA-equities-….csv` | Splits and bonuses |

Take about a year of price files if you can. The day is read from inside the file, so its name does not matter.

Sectors are in none of them. Make a CSV with the columns `Symbol` and `Industry` for the stocks you care about. NSE's
index lists have both columns, but the terms of niftyindices.com don't allow copying them without written permission.

## 2. Load them

`OPENQUANT_DATA_DIR` is the folder that the app reads. The commands don't read `.env`, so give them the same value.

```bash
export OPENQUANT_DATA_DIR="$PWD/data/openquant"   # the same full path as in .env
load="uv run --all-packages python -m harness_market.real_data"

$load prices ~/nse/BhavCopy_NSE_CM_*.zip
$load names --securities ~/nse/NSE_CM_security_23122026.csv.gz --bands ~/nse/sec_list.csv \
  --day 2026-12-23 --sectors ~/nse/sectors.csv    # --sectors is optional
$load actions ~/nse/CF-CA-equities-*.csv
```

With Docker, the folder is already set. Hand the files to the container:

```bash
docker compose run --rm --volume "$HOME/nse:/files:ro" api \
  sh -c 'python -m harness_market.real_data prices /files/BhavCopy_NSE_CM_*.zip'
```

Every command can be repeated: a file that is already in changes nothing. The running app sees new files by itself.

## 3. Check

```bash
$load check
```

It ends with an error code when it finds a problem, and names each one:

| It says | What to do |
|---|---|
| Days with no price file | Save that day's file and load it |
| Gaps in a stock's prices | The stock was suspended, did not trade, or was outside the EQ series, the only one the app reads. Nothing to load |
| Jumps that no loaded split or bonus explains | A close moved more than 20%. Look for a split, bonus or demerger on that day. Real news can do this too |
| No name | Load a newer security file |
| No sector | Add it to your CSV. This does not count as a problem |
| No price on the last day | Delisted, renamed, suspended or moved out of EQ. The app leaves these out of its lists |
| Years without a holiday list | Missing days of that year can't be seen |

Not caught: a bonus smaller than 1 for 4, because it moves the price less than 20%. Dividends and rights issues are not
adjusted for. After a renaming, the old prices stay under the old symbol.

**To add a split or bonus by hand**, load a CSV of your own:

```csv
SYMBOL,SERIES,PURPOSE,EX-DATE
ALPHA,EQ,Face Value Split From Rs 10 To Rs 2,23-Dec-2026
ALPHA,EQ,Bonus 1:1,23-Dec-2026
```

A row for the same stock, day and type replaces the old one. If a wrong day was loaded, correct the CSV and load **all**
your files again with `actions --replace`, which forgets the earlier ones.

## 4. Turn it on

In `.env`, then restart the app:

```bash
MARKET_PROVIDER=bhavcopy
# No download. With true, the worker fetches each evening's file from NSE.
MARKET_SYNC=false
# The folder from step 2. Leave it empty with Docker, which sets its own.
OPENQUANT_DATA_DIR=/full/path/to/data/openquant
```

`INSTRUMENTS_FILE` may name `reference/instruments.csv` in the same folder. Paper orders then follow each stock's tick
size, lot size and price band, from the day you gave as `--day`.

**Each evening** after that, save the day's price file, run `prices` with it, then `check`. Load the corporate actions
again about once a week: NSE lists them ahead, and one counts only from its ex-date. Load the security file again when
`check` finds a stock without a name.

To go back to the sample companies, set `MARKET_PROVIDER=synthetic`. The loaded files stay.
