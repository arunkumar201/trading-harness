import { expect, it } from "vitest";

import { testApi } from "./testing";

it("has announcements that nobody could take for real ones, and none for most stocks", async () => {
  const api = testApi();
  const { announcements, meta } = await api.getAnnouncements("RELIANCE");
  expect(announcements).toHaveLength(3);
  expect(announcements.every(({ subject }) => subject.startsWith("Sample: "))).toBe(true);
  expect(announcements.map(({ date }) => date)).toEqual(["2026-12-21", "2026-12-16", "2026-12-09"]);
  expect(meta.synthetic).toBe(true);
  expect((await api.getAnnouncements("SBIN")).announcements).toEqual([]);
  expect((await api.getAnnouncementFeed(null)).announcements).toHaveLength(8);
  const two = (await api.getAnnouncementFeed(["TCS", "ITC"])).announcements;
  expect(two.map(({ symbol }) => symbol)).toEqual(["TCS", "ITC", "TCS"]);
});

it("links sample headlines to stocks of the sample market, or to the one asked for", async () => {
  const api = testApi();
  const all = await api.getImpacts(null);
  const headlines = new Set((await api.getEvents(50)).events.map(({ id }) => id));
  const known = new Set((await api.listInstruments()).instruments.map(({ symbol }) => symbol));
  expect(all.events).toHaveLength(3);
  expect(all.events.every(({ id }) => headlines.has(id))).toBe(true);
  const stocks = all.events.flatMap(({ links }) => links.flatMap((link) => link.stocks));
  expect(stocks.every((stock) => known.has(stock))).toBe(true);
  expect(all.meta).toMatchObject({ synthetic: true, stocks_synthetic: true });

  const one = await api.getImpacts("ONGC");
  expect(one.events.map(({ links }) => links.map((link) => link.stocks))).toEqual([[["ONGC"]]]);
  await expect(api.getImpacts("NOPE")).rejects.toMatchObject({ status: 404 });
});
