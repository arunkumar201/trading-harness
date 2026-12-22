import type { SampleMarket } from "../market/market";
import { isoDate } from "../market/session";
import { toRupees } from "../money";

/** Finished sessions only, in rupees. Each symbol's arrays line up with `dates`. */
export interface PricePanel {
  dates: string[];
  symbols: string[];
  open: Float64Array[];
  close: Float64Array[];
}

const inRupees = (values: Int32Array) => Float64Array.from(values, toRupees);

export function pricePanel(market: SampleMarket, symbols: readonly string[]): PricePanel {
  return {
    dates: Array.from(market.days, isoDate),
    symbols: [...symbols],
    open: symbols.map((symbol) => inRupees(market.daily(symbol).open)),
    close: symbols.map((symbol) => inRupees(market.daily(symbol).close)),
  };
}
