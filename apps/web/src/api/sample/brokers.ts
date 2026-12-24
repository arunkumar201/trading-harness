import { ApiError } from "../client";
import type { Broker, BrokerHolding, BrokerLogin, BrokerPortfolio } from "../types";
import { newId } from "./ids";
import { barsFor } from "./market/bars";
import type { SampleMarket } from "./market/market";
import { isoDate } from "./market/session";
import { toMoney, toPaise } from "./money";
import { isRecord, JsonStore } from "./storage";

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;
const LOGIN_MS = 10 * MINUTE;
/** 06:00 in India, in UTC. */
const LOGIN_ENDS = 30 * MINUTE;
const HOLDINGS = 5;
const HELD_SINCE_S = (90 * DAY) / 1000;

const PRETEND = "A pretend broker inside this app, to try how connecting works. ";
const READS_ONLY = " It reads only and cannot place orders.";

type Offer = Pick<Broker, "id" | "title" | "markets" | "currencies" | "notice">;
const OFFERS: readonly Offer[] = [
  {
    id: "practice",
    title: "Practice broker (India)",
    markets: ["NSE"],
    currencies: ["INR"],
    notice: `${PRETEND}Made-up holdings at this app's prices.${READS_ONLY}`,
  },
  {
    id: "practice-global",
    title: "Practice broker (US shares)",
    markets: ["NASDAQ", "NYSE Arca"],
    currencies: ["USD"],
    notice: `${PRETEND}Made-up holdings and prices. From India, money goes abroad only under the Liberalised Remittance Scheme, which bars margin and derivatives.${READS_ONLY}`,
  },
  {
    id: "practice-currency",
    title: "Practice broker (currencies)",
    markets: ["NSE currency derivatives"],
    currencies: ["INR", "USD"],
    notice: `${PRETEND}Made-up currency futures and rates. Residents of India may trade foreign exchange only on NSE, BSE, MSE or a platform that the RBI authorised.${READS_ONLY}`,
  },
];

/** The same accounts as in packages/harness/src/harness/brokers.py. */
const ABROAD: Record<string, Omit<BrokerPortfolio, "as_of">> = {
  "practice-global": {
    holdings: [
      share("AAPL", "NASDAQ", "equity", "12", "180.00", "192.40", "2308.80", "148.80"),
      share("MSFT", "NASDAQ", "equity", "5", "410.00", "398.25", "1991.25", "-58.75"),
      share("VOO", "NYSE Arca", "etf", "3", "480.00", "512.10", "1536.30", "96.30"),
    ],
    cash: [{ currency: "USD", amount: "1200.00" }],
  },
  "practice-currency": {
    holdings: [
      future("USDINR", "INR", "2", "84.2500", "84.9000", "169800.00", "1300.00"),
      future("EURINR", "INR", "-1", "92.1000", "91.6500", "-91650.00", "450.00"),
      future("EURUSD", "USD", "1", "1.0850", "1.0790", "1079.00", "-6.00"),
    ],
    cash: [
      { currency: "INR", amount: "50000.00" },
      { currency: "USD", amount: "0.00" },
    ],
  },
};

function share(
  symbol: string,
  market: string,
  asset_type: "equity" | "etf",
  quantity: string,
  average_price: string,
  last_price: string,
  value: string,
  profit: string,
): BrokerHolding {
  const prices = { average_price, last_price, value, profit };
  return { symbol, market, asset_type, currency: "USD", quantity, multiplier: 1, ...prices };
}

function future(
  symbol: string,
  currency: string,
  quantity: string,
  average_price: string,
  last_price: string,
  value: string,
  profit: string,
): BrokerHolding {
  return {
    symbol,
    market: "NSE",
    asset_type: "currency_future",
    currency,
    quantity,
    multiplier: 1000,
    average_price,
    last_price,
    value,
    profit,
  };
}

/** When each connected broker was connected, in Unix ms. The login's end follows from it. */
type Connected = Record<string, number>;
const isConnected = (value: unknown): value is Connected =>
  isRecord(value) && Object.values(value).every((time) => typeof time === "number");

/** The first 06:00 in India after `time`. */
const loginEnd = (time: number): number =>
  (Math.floor((time - LOGIN_ENDS) / DAY) + 1) * DAY + LOGIN_ENDS;

/** The practice brokers, connected in this browser. */
export class SampleBrokers {
  private readonly market: SampleMarket;
  private readonly store: JsonStore<Connected>;
  private readonly now: () => number;
  private readonly connected: Connected;
  private readonly logins = new Map<string, { state: string; until: number }>();

  constructor(market: SampleMarket, storage: Storage | null, now: () => number) {
    this.market = market;
    this.now = now;
    this.store = new JsonStore(storage, "harness.sample.brokers", 1, isConnected);
    this.connected = this.store.load() ?? {};
  }

  list(): Broker[] {
    return OFFERS.map((offer) => {
      const since = this.connected[offer.id];
      return {
        ...structuredClone(offer),
        sample: true,
        state: this.stateOf(offer.id),
        account_label: since === undefined ? null : "PRACTICE",
        connected_at: since === undefined ? null : new Date(since).toISOString(),
        expires_at: since === undefined ? null : new Date(loginEnd(since)).toISOString(),
      };
    });
  }

  connect(id: string): BrokerLogin {
    this.offer(id);
    const state = newId("login");
    this.logins.set(id, { state, until: this.now() + LOGIN_MS });
    return { state, login_url: null };
  }

  finish(id: string, { state, code }: { state: string; code: string }): Broker[] {
    this.offer(id);
    const login = this.logins.get(id);
    if (login?.state !== state || login.until <= this.now()) {
      throw new ApiError("conflict", "This login ran out or was used. Start again.", 409);
    }
    this.logins.delete(id);
    if (code !== "practice") {
      throw new ApiError("tool_error", "The practice login didn't finish. Start again.", 400);
    }
    this.connected[id] = this.now();
    this.store.save(this.connected);
    return this.list();
  }

  disconnect(id: string): Broker[] {
    this.offer(id);
    if (this.stateOf(id) === "not_connected") {
      throw new ApiError("not_found", "That broker isn't connected.", 404);
    }
    this.logins.delete(id);
    delete this.connected[id];
    this.store.save(this.connected);
    return this.list();
  }

  portfolio(id: string): BrokerPortfolio {
    const { title } = this.offer(id);
    if (this.connected[id] === undefined) {
      throw new ApiError("conflict", `Connect ${title} first.`, 409);
    }
    if (this.stateOf(id) === "login_needed") {
      throw new ApiError("conflict", `Log in to ${title} again for today.`, 409);
    }
    const account = ABROAD[id] ?? this.indianShares();
    return { ...structuredClone(account), as_of: isoDate(this.market.session) };
  }

  private stateOf(id: string): Broker["state"] {
    const since = this.connected[id];
    if (since !== undefined) return loginEnd(since) > this.now() ? "connected" : "login_needed";
    return (this.logins.get(id)?.until ?? 0) > this.now() ? "waiting" : "not_connected";
  }

  private offer(id: string): Offer {
    const offer = OFFERS.find((one) => one.id === id);
    if (!offer) throw new ApiError("not_found", "There is no broker by that name.", 404);
    return offer;
  }

  private indianShares(): Omit<BrokerPortfolio, "as_of"> {
    const holdings = this.market.instruments.slice(0, HOLDINGS).map(({ symbol }, i) => {
      const bars = barsFor(this.market, symbol, "1d");
      const last = bars.at(-1);
      const first = last && bars.find(({ time }) => time >= last.time - HELD_SINCE_S);
      const [bought, now] = [toPaise(first?.close ?? 0), toPaise(last?.close ?? 0)];
      const quantity = 10 * (i + 1);
      return {
        symbol,
        market: "NSE",
        asset_type: "equity" as const,
        currency: "INR",
        quantity: String(quantity),
        multiplier: 1,
        average_price: toMoney(bought),
        last_price: toMoney(now),
        value: toMoney(now * quantity),
        profit: toMoney((now - bought) * quantity),
      };
    });
    return { holdings, cash: [{ currency: "INR", amount: "25000.00" }] };
  }
}
