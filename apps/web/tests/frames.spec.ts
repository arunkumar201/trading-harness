import { expect, type Page } from "@playwright/test";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { cpus, loadavg } from "node:os";

import { signIn, test } from "./stack/fixtures";

const STOCKS = 500;
const ROWS = 100;
const CHANGES_PER_SECOND = 2000;
const SECONDS = 20;
/** As the backend: changes within this time share an event. See `_TOGETHER` in quotes.py. */
const TOGETHER_MS = 50;
/** As the backend: a quiet stream still writes a line. See `KEEP_ALIVE_SECONDS` in quotes.py. */
const KEEP_ALIVE_MS = 2000;
/** The target of the 95th percentile. It is reported and fails nothing: machines differ too much. */
const TARGET_MS = 32;

// Recording the page would be a load of its own.
test.use({ settings: { STOCKS: String(STOCKS) }, trace: "off", screenshot: "off" });

/** A price stream at an exact rate, which the backend's own sample feed doesn't promise. */
async function startFeed() {
  const changes = new Map<string, number>();
  let rate = 0;
  let sent = 0;
  const price = (symbol: string) => 1000 + (changes.get(symbol) ?? 0) * 0.05;
  const event = (seq: number, symbols: string[]) => {
    const quotes = symbols.map((symbol) => ({
      symbol,
      last: price(symbol),
      open: 1000,
      high: 9999,
      low: 1000,
      prev_close: 1000,
      volume: changes.get(symbol) ?? 0,
      time: new Date().toISOString(),
      quality: "ok",
    }));
    const meta = {
      source: "Made-up prices of a speed test",
      as_of: "2026-12-18",
      adjusted: true,
      synthetic: true,
      issues: [],
    };
    return `event: quotes\ndata: ${JSON.stringify({ seq, quotes, meta })}\n\n`;
  };
  const server = createServer((request, response) => {
    const { searchParams } = new URL(request.url ?? "", "http://feed");
    const symbols = (searchParams.get("symbols") ?? "").split(",").filter(Boolean);
    response.writeHead(200, { "Content-Type": "text/event-stream" });
    let seq = 1;
    response.write(event(seq, symbols));
    let spoke = performance.now();
    let next = 0;
    let due = 0;
    let before = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      // By the time that passed, so that a late timer sends more and the rate holds.
      due += ((now - before) / 1000) * rate;
      before = now;
      const batch: string[] = [];
      for (; due >= 1; due -= 1) {
        const symbol = symbols[next++ % symbols.length] ?? "";
        changes.set(symbol, (changes.get(symbol) ?? 0) + 1);
        batch.push(symbol);
      }
      sent += batch.length;
      if (batch.length) response.write(event((seq += 1), batch));
      else if (now - spoke < KEEP_ALIVE_MS) return;
      else response.write(": still working\n\n");
      spoke = now;
    }, TOGETHER_MS);
    response.on("close", () => clearInterval(timer));
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    price,
    sent: () => sent,
    setRate: (value: number) => (rate = value),
    close: () => {
      server.closeAllConnections();
      server.close();
    },
  };
}

/** The time from each frame to the next, in ms, over some seconds. */
const frameTimes = (page: Page, seconds: number) =>
  page.evaluate(
    (ms) =>
      new Promise<number[]>((done) => {
        const times: number[] = [];
        let before = performance.now();
        const start = before;
        const frame = () => {
          const now = performance.now();
          times.push(now - before);
          before = now;
          if (now - start < ms) requestAnimationFrame(frame);
          else done(times.slice(1));
        };
        requestAnimationFrame(frame);
      }),
    seconds * 1000,
  );

function summary(times: number[]) {
  const sorted = times.toSorted((a, b) => a - b);
  const at = (share: number) => (sorted[Math.floor(sorted.length * share)] ?? NaN).toFixed(1);
  const inTime = times.filter((time) => time < TARGET_MS).length / times.length;
  return (
    `${times.length} frames, p50 ${at(0.5)} ms, p95 ${at(0.95)} ms, p99 ${at(0.99)} ms, ` +
    `longest ${sorted.at(-1)?.toFixed(1)} ms, ${(inTime * 100).toFixed(1)}% under ${TARGET_MS} ms`
  );
}

/** The symbols of the watchlist rows that are whole on the screen. */
const rowsOnScreen = (page: Page) =>
  page.getByRole("list", { name: "Watchlist" }).evaluate((list) => {
    const { top, bottom } = list.getBoundingClientRect();
    return [...list.querySelectorAll<HTMLElement>("[data-row]")]
      .filter((row) => {
        const box = row.getBoundingClientRect();
        return box.top >= top && box.bottom <= Math.min(bottom, innerHeight);
      })
      .map((row) => row.dataset.row ?? "");
  });

test("draws 100 rows while 500 stocks change 2,000 times a second", async ({ page }, testInfo) => {
  const feed = await startFeed();
  try {
    await page.route(/\/api\/v1\/market\/stream/, (route) =>
      route.continue({ url: feed.url + new URL(route.request().url()).search }),
    );
    // Tall enough for the rows, with the whole left column for them.
    await page.setViewportSize({ width: 1440, height: 3000 });
    await page.goto("/?hide=movers");
    await signIn(page);
    await expect(page.getByRole("list", { name: "Watchlist" })).toBeVisible();
    const origin = new URL(page.url()).origin;
    const { instruments } = await (await page.request.get("/api/v1/market/instruments")).json();
    const symbols = instruments.map(({ symbol }: { symbol: string }) => symbol).slice(0, STOCKS);
    expect(symbols).toHaveLength(STOCKS);
    const { version } = await (await page.request.get("/api/v1/preferences/watchlist")).json();
    const saved = await page.request.post("/api/v1/preferences/watchlist", {
      headers: { Origin: origin },
      data: { symbols, version },
    });
    expect(saved.ok()).toBe(true);
    await page.reload();
    await expect(page.locator("[data-row]")).toHaveCount(STOCKS);
    await expect(page.getByRole("banner")).toContainText("Prices live");
    await expect(page.locator("canvas").first()).toBeVisible();
    const rows = await rowsOnScreen(page);
    expect(rows.length).toBeGreaterThanOrEqual(ROWS);

    const quiet = await frameTimes(page, 5);
    feed.setRate(CHANGES_PER_SECOND);
    const before = feed.sent();
    const start = performance.now();
    const busy = await frameTimes(page, SECONDS);
    const rate = (feed.sent() - before) / ((performance.now() - start) / 1000);
    feed.setRate(0);

    const report = [
      `${rows.length} rows on screen, ${STOCKS} stocks, ${Math.round(rate)} changes a second`,
      `prices still:  ${summary(quiet)}`,
      `prices moving: ${summary(busy)}`,
      `machine: ${cpus().length} processors, load average ${loadavg()[0]?.toFixed(1)}`,
    ].join("\n");
    console.warn(report);
    testInfo.annotations.push({ type: "frame times", description: report });

    // The numbers count only if the load was there, and every price got to its row.
    expect(rate).toBeGreaterThan(CHANGES_PER_SECOND * 0.95);
    const expected = Object.fromEntries(
      rows.map((symbol) => [
        symbol,
        feed.price(symbol).toLocaleString("en-IN", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }),
      ]),
    );
    await expect
      .poll(() =>
        page.evaluate(
          (prices) =>
            Object.entries(prices).filter(
              ([symbol, price]) =>
                !document
                  .querySelector(`[data-row="${CSS.escape(symbol)}"]`)
                  ?.textContent?.includes(price),
            ),
          expected,
        ),
      )
      .toEqual([]);
  } finally {
    feed.close();
  }
});
