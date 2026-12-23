import { exchangeOf, tickerOf } from "@/lib/instrument";
import type { Quote } from "../../types";
import { at } from "../money";
import {
  BSE_VOLUME,
  buildHistory,
  type DailySeries,
  type DayPlan,
  type MarketHistory,
} from "./history";
import { COMPANIES, INSTRUMENTS, type SampleInstrument } from "./instruments";
import { LiveSymbol, MAX_LOT } from "./live-symbol";
import { buildMinutes, type MinuteBars } from "./minutes";
import { createRandom, type Random } from "./random";
import { clockAt, LIVE_MINUTES, sessionAt } from "./session";

export type MoveListener = (changed: ReadonlySet<string>) => void;

export interface MarketOptions {
  seed: number;
  now: () => number;
  tickMs: number;
}

/** After this long without a tick, a read moves every price on first, so polling alone sees changes. */
const IDLE_MS = 1000;
const SHARE_PER_TICK = 0.25;

/** The simulated exchange. Everyone who asks sees the same prices, because there is one of these. */
export class SampleMarket {
  readonly instruments: readonly SampleInstrument[] = INSTRUMENTS;
  readonly companies: readonly SampleInstrument[] = COMPANIES;
  private readonly options: MarketOptions;
  private readonly random: Random;
  private readonly listeners = new Set<MoveListener>();
  private readonly live = new Map<string, LiveSymbol>();
  private history: MarketHistory;
  private currentSession = 0;
  private movedAt = 0;
  private streams = 0;
  private timer: ReturnType<typeof setInterval> | null = null;

  constructor(options: MarketOptions) {
    this.options = options;
    this.random = createRandom(options.seed, "ticks");
    this.history = this.openSession(sessionAt(options.now()));
  }

  /** The current session, in days since 1970. */
  get session(): number {
    return this.currentSession;
  }

  /** Completed sessions, oldest first. */
  get days(): Int32Array {
    return this.history.days;
  }

  has(symbol: string): boolean {
    return this.live.has(symbol);
  }

  /** Paise. */
  last(symbol: string): number {
    return this.symbol(symbol).last;
  }

  /** Paise. */
  previousClose(symbol: string): number {
    return this.symbol(symbol).previousClose;
  }

  /** The close of a completed session. Paise. */
  closeOn(symbol: string, day: number): number {
    return at(this.daily(symbol).close, this.days.indexOf(day));
  }

  quote(symbol: string): Quote {
    return this.symbol(symbol).quote();
  }

  daily(symbol: string): DailySeries {
    const series = this.history.series.get(symbol);
    if (!series) throw new RangeError(`Unknown symbol ${symbol}`);
    return series;
  }

  /** The current session so far. Read bars 0 to `count` - 1 only: the rest has not happened. */
  today(symbol: string): { bars: MinuteBars; count: number } {
    const live = this.symbol(symbol);
    return { bars: live.bars, count: live.minute + 1 };
  }

  /** The minutes of a completed session, by its place in `days`. */
  minutesOf(symbol: string, index: number): MinuteBars {
    const series = this.daily(symbol);
    const day: DayPlan = {
      open: at(series.open, index),
      high: at(series.high, index),
      low: at(series.low, index),
      close: at(series.close, index),
      volume: at(series.volume, index),
    };
    return buildMinutes(day, this.minuteRandom(symbol, at(this.days, index)));
  }

  /** Hears about every change of price, in the order the listeners were added. */
  onMove(listener: MoveListener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** Like `onMove`, and keeps the prices ticking until the returned function is called. */
  stream(listener: MoveListener): () => void {
    const remove = this.onMove(listener);
    this.streams += 1;
    this.timer ??= setInterval(() => this.tick(), this.options.tickMs);
    let active = true;
    return () => {
      if (!active) return;
      active = false;
      remove();
      this.streams -= 1;
      if (this.streams > 0 || this.timer === null) return;
      clearInterval(this.timer);
      this.timer = null;
    };
  }

  /** Brings the market up to the present. Call before reading it. */
  sync(): void {
    if (this.options.now() - this.movedAt >= IDLE_MS) this.moveSome(1);
  }

  private tick(): void {
    this.moveSome(SHARE_PER_TICK);
  }

  private moveSome(share: number): void {
    const now = this.options.now();
    this.movedAt = now;
    // A clock that is set back must not reopen a session that is over.
    const session = Math.max(this.currentSession, sessionAt(now));
    const rolled = session !== this.currentSession;
    if (rolled) this.history = this.openSession(session);
    const clock = clockAt(now, session);
    const changed = new Set<string>();
    for (const live of this.live.values()) {
      const jumped = live.advance(clock);
      if (!rolled && !jumped && this.random.next() >= share) continue;
      live.move(clock.fraction, this.random);
      changed.add(live.symbol);
    }
    for (const listener of this.listeners) listener(changed);
  }

  private openSession(session: number): MarketHistory {
    const history = buildHistory(this.instruments, session, this.options.seed);
    const clock = clockAt(this.options.now(), session);
    this.currentSession = session;
    this.live.clear();
    for (const [symbol, plan] of history.plans) {
      const closes = history.series.get(symbol)?.close ?? [];
      const bars = buildMinutes(plan, this.minuteRandom(symbol, session), LIVE_MINUTES);
      const live = new LiveSymbol(
        symbol,
        at(closes, closes.length - 1),
        bars,
        exchangeOf(symbol) === "BSE" ? MAX_LOT * BSE_VOLUME : MAX_LOT,
      );
      live.advance(clock);
      this.live.set(symbol, live);
    }
    this.movedAt = this.options.now();
    return history;
  }

  private symbol(symbol: string): LiveSymbol {
    const live = this.live.get(symbol);
    if (!live) throw new RangeError(`Unknown symbol ${symbol}`);
    return live;
  }

  /** Both listings of a company take the same path through a day. */
  private minuteRandom(symbol: string, day: number): Random {
    return createRandom(this.options.seed, "minutes", tickerOf(symbol), day);
  }
}
