# Human testing

Use the app for real tasks and write down what is wrong or slow (issue #109). Do the list on several days, during market hours. Do each task without help. If you need help, that is a finding.

## Before you start

1. Run `scripts/start.sh` (needs Docker) or `scripts/dev.sh`, and open http://localhost:3100.
2. Press **Sign in**. Leave the name empty and give `HARNESS_PASSWORD` from `.env`, or make the first admin account on the screen that shows. A new clone has an empty paper account.
3. Use a desktop window.

With no keys, prices, companies and news are made up and marked **Sample**, and no AI model is connected. Stocks have names such as ZELQORA and NIRMANOX. For real prices see [real-data.md](../real-data.md).

## Known gaps

Don't report these again. Note it if they get in your way.

- **Why it moved:** with no AI model, the chat gives the move, points for and against, and headlines. It names no cause.
- **Research sources:** sample sources have no links, so you can only check a claim against the words quoted in the app.
- **Finding a stock with Ctrl K:** typing part of a name and pressing Enter can run an action instead. `nirma` puts **Open Positions** first, and `nimbra` puts **Chart in 1m bars** first. Type the whole symbol, or pick the stock in the list.
- **Stock search** is being rebuilt (#323 to #327). Task 1 tests what there is today.

## Tasks

The browser test under each task covers its main steps, on sample data. "Full app" tests run the web app with the real backend. "Web only" tests run it without one. `scripts/test.sh e2e` runs them all. The tests are in `apps/web/tests`.

### 1. Find a stock

1. Open the **Screener** tab and type `NIRMANOX` in its search box.
2. Press the button that adds NIRMANOX to the watchlist.
3. Open the **Watchlist** and press NIRMANOX.

**You should see:** one match, then the stock in your watchlist, then its chart. A reload keeps the stock. Also try the box **Add symbol or company** above the watchlist, and Ctrl K (or ⌘ K).

**Tests** (full app, `stack/screens.spec.ts`): "screener: filters the stocks and adds one to the watchlist", "watchlist: opens a stock on the chart and keeps the choice after a reload". No browser test types in the watchlist box or searches for a stock with Ctrl K.

### 2. Read its chart

1. Look at the daily chart. Move the pointer over it.
2. Choose **1W**, then **1m**, **5m**, **15m** and **1h**.
3. Reload the page.

**You should see:** the price, the day's change, and open, high, low and close under the pointer. Each timeframe draws, or says that it has no prices for it. The reload keeps your choice.

**Tests:** "chart: draws daily and weekly bars" (full app, `stack/screens.spec.ts`), "draws every timeframe and keeps the choice after a reload" (web only, `workspace.spec.ts`).

### 3. Ask the chat why it moved

1. With ZELQORA on the chart, open the **Chat** tab.
2. Ask `Why did ZELQORA move?`

**You should see:** the price and its change from the last close, **For it**, **Against it**, **Not known**, and headlines about the company. It says that the data is synthetic. Note whether this answers your question.

**Test** (full app, `stack/human-tasks.spec.ts`): "chat: asked why a stock moved, shows the move, both sides and the headlines".

### 4. Draft and confirm a paper order

1. In the **Chat** tab, send `/buy ZELQORA 2`.
2. Look at the **Orders** tab before you go on.
3. Press **Confirm** on the card, and look at **Orders** and **Positions** again.

**You should see:** a card that says it is placed only if you confirm, and no new order before you do. After **Confirm**, a filled order and 2 more shares. Made-up live prices fill it within seconds. With real prices it says **Waiting** until the next session's close or later.

**Test** (full app, `stack/main-path.spec.ts`): "goes from sign-in through a chat order to a fill, a position and an alert". It has no live prices, so the order waits and then fills at the next close.

### 5. Set an alert

1. Open the **Alerts** tab. Type `1` in **Price, ₹** and press **Add alert**.
2. Type a price a little above the current one and add it.
3. Reload the page.

**You should see:** the first is refused because it is already true. The second stays in the list, also after the reload. When the price goes above it, the app says so. Note it if no message comes.

**Tests** (full app): "alerts: keeps an alert and refuses one that is already true" (`stack/screens.spec.ts`). The message is covered by the order test of task 4.

### 6. Stop trading

1. Press **Stop trading** in the top bar, then pick **Done for now**.
2. Try to place an order.
3. Press **Allow trading again** and confirm. It may ask for your password.

**You should see:** **Halted** in the top bar, **Review order** switched off, and waiting orders cancelled. Shares you hold stay. Afterwards **Active** again. Ctrl Shift Backspace stops too.

**Test** (web only, `workspace.spec.ts`): "stops trading and refuses orders until it is allowed again".

### 7. Run two backtests and compare them

1. Open the **Backtests** tab and press **Run backtest**.
2. Set **Slippage, bps** to `50` and run again.
3. Tick both runs in the list and press **Compare 2 runs**.

**You should see:** returns after costs, the largest fall and warnings. Then both runs side by side, with a note that they were not tested alike: slippage differs.

**Test** (web only, `workspace.spec.ts`): "runs two backtests and compares them".

### 8. Read a research report and check two sources

1. Open the **Research** tab and press **Research ZELQORA**. Wait for the report.
2. Read **For the stock** and **Against the stock**.
3. Under a claim, press **Source 1** or whichever number it shows. Do this for two claims.

**You should see:** a note that no AI model wrote the report. Each press jumps to a source with a title, where it came from, its date and the quoted words. Check that the words say what the claim says.

**Test** (full app, `stack/human-tasks.spec.ts`): "research: two claims lead to sources that say what they say".

### 9. Daily leads

1. In the sidebar, press **Daily Leads**.
2. Read one card and press **Open chart** on it.
3. Open **Evening brief**, then **Past leads**.

**You should see:** the date of the prices and **Sample**. Each lead has reasons, what speaks against it, what would prove it wrong, and its sources. **No leads that day** is a normal answer. A new install has no past leads yet, and may say **No list is saved yet** until a session's list is saved.

**Test** (web only, `workspace.spec.ts`): "reads the daily leads, opens one on the chart and looks back at past ones". No browser test shows a list that the backend saved.

## Your notes

Copy this table for each day.

Date: ______  Prices: sample / real

| Task | Done without help? | Time taken | What was unclear, wrong or slow | must / should / later | Issue |
|---|---|---|---|---|---|
| 1. Find a stock | | | | | |
| 2. Read its chart | | | | | |
| 3. Ask why it moved | | | | | |
| 4. Paper order | | | | | |
| 5. Alert | | | | | |
| 6. Stop trading | | | | | |
| 7. Two backtests | | | | | |
| 8. Research and sources | | | | | |
| 9. Daily leads | | | | | |

For each problem, [open a bug](https://github.com/arunkumar201/trading-harness/issues/new?template=bug.yml) with the steps, what you expected and what happened. Never paste a key, a password or a token.

Testing is finished when every task was done without help and every **must** finding is closed.
