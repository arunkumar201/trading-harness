import { describe, expect, it } from "vitest";

import {
  compareKeys,
  exchangeOf,
  isIndex,
  labelOf,
  marketOf,
  tickerOf,
  toInstrumentId,
  toKey,
} from "./instrument";

describe("instrument names", () => {
  it("keeps NSE symbols bare and BSE symbols prefixed", () => {
    expect(toKey("NSE:INFY")).toBe("INFY");
    expect(toKey(" infy ")).toBe("INFY");
    expect(toKey("BSE:INFY")).toBe("BSE:INFY");
  });

  it("reads the exchange and the ticker back", () => {
    expect([exchangeOf("INFY"), tickerOf("INFY")]).toEqual(["NSE", "INFY"]);
    expect([exchangeOf("BSE:M&M"), tickerOf("BSE:M&M")]).toEqual(["BSE", "M&M"]);
  });

  it("names the exchange in words only when it is not NSE", () => {
    expect([labelOf("INFY"), labelOf("BSE:INFY")]).toEqual(["INFY", "INFY BSE"]);
  });

  it("sorts by ticker, NSE first", () => {
    expect(["BSE:ACC", "TCS", "BSE:TCS", "ACC"].sort(compareKeys)).toEqual([
      "ACC",
      "BSE:ACC",
      "TCS",
      "BSE:TCS",
    ]);
  });

  it("tells an index from a stock of the same name", () => {
    expect([isIndex("INDEX:SAMPLE"), isIndex("SAMPLE")]).toEqual([true, false]);
    expect([marketOf("INDEX:SAMPLE"), tickerOf("INDEX:SAMPLE")]).toEqual(["INDEX", "SAMPLE"]);
    expect(labelOf("INDEX:SAMPLE")).toBe("SAMPLE INDEX");
    expect(toInstrumentId("INDEX:SAMPLE")).toBe("INDEX:SAMPLE");
  });

  it("writes the exchange in front for the other services", () => {
    expect(toInstrumentId("INFY")).toBe("NSE:INFY");
    expect(toInstrumentId("BSE:INFY")).toBe("BSE:INFY");
  });
});
