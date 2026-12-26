import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import type { Instrument } from "@/api/types";
import { renderPanel } from "@/test/render";
import { INDIA_ALONE, makeDollarAccount, TWO_MARKETS, US } from "@/test/two-markets";

import { useIntents, usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

const SHARE: Instrument = {
  symbol: US,
  name: "Harbylux Foods (sample)",
  sector: "Food",
  exchange: "NYSE",
  isin: null,
};
const params = () => Object.fromEntries(new URLSearchParams(window.location.search));
const picker = () => screen.findByRole("button", { name: /^Market:/ });

type User = Awaited<ReturnType<typeof open>>["user"];
/** jsdom has no layout, so a click lands on the handle that resizes. The keyboard goes where it should. */
async function press(user: User, button: HTMLElement) {
  act(() => button.focus());
  await user.keyboard("{Enter}");
}

async function open(search = "", methods: Partial<HarnessApi> = {}) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  window.history.pushState(null, "", `/${search}`);
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  const listed = await api.listInstruments();
  const view = renderPanel(<Workspace onSignedOut={() => {}} />, {
    ...api,
    getMarkets: async () => TWO_MARKETS,
    listInstruments: async () => ({ ...listed, instruments: [...listed.instruments, SHARE] }),
    getAccount: async () => makeDollarAccount(),
    ...methods,
  });
  await waitFor(() => expect(params()).toHaveProperty("dock"));
  return view;
}

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useIntents.setState(useIntents.getInitialState(), true);
});

it("is not there with India alone, and neither is a word on opening hours", async () => {
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  const getMarkets = vi.fn(async () => INDIA_ALONE);
  const { user } = await open("", {
    getMarkets,
    listInstruments: api.listInstruments,
    getAccount: api.getAccount,
  });
  await waitFor(() => expect(getMarkets).toHaveBeenCalled());
  await screen.findByRole("form", { name: "Paper order" });
  expect(screen.queryByRole("button", { name: /^Market:/ })).toBeNull();
  expect(document.body).not.toHaveTextContent(/Open until|Market closed|Indian shares only|\$/);
  await press(user, screen.getByRole("button", { name: "More actions" }));
  expect(await screen.findByRole("menuitem", { name: "Assistant" })).toBeVisible();
  expect(screen.queryByRole("menuitemradio")).toBeNull();
  expect(params()).not.toHaveProperty("market");
});

it("says which market is on screen, and names the holiday of one while the other is open", async () => {
  const { user } = await open();
  expect(await picker()).toHaveTextContent("Market: India, Open");
  await press(user, await picker());
  const choices = await screen.findAllByRole("menuitemradio");
  expect(choices.map((one) => one.textContent)).toEqual([
    "IndiaOpen until 26 Nov, 15:30 IST",
    "United StatesMarket closed, Thanksgiving Day. Opens 27 Nov, 20:00 IST (27 Nov, 09:30 EST)",
  ]);
  expect(choices[0]).toBeChecked();
});

it("moves to a share of the other market by keyboard, and keeps that in the address", async () => {
  const { user } = await open();
  await press(user, await picker());
  await screen.findAllByRole("menuitemradio");
  await user.keyboard("{ArrowDown}{Enter}");
  await waitFor(() => expect(params()).toMatchObject({ symbol: US, market: "US" }));
  expect(await picker()).toHaveTextContent("United States, Market closed, Thanksgiving Day");
  const ticket = screen.getByRole("region", { name: "Trade" });
  expect(ticket).toHaveTextContent("NYSE: Market closed, Thanksgiving Day.");

  await press(user, await picker());
  await user.click(await screen.findByRole("menuitemradio", { name: /^India/ }));
  await waitFor(() => expect(params()).not.toHaveProperty("market"));
  expect(params()["symbol"]).toBe(usePreferences.getState().symbol);
  expect(ticket).toHaveTextContent("NSE: Open until 26 Nov, 15:30 IST");
});

it("opens a link to a market, and the share in a link counts more than its market", async () => {
  const first = await open("?market=US");
  await waitFor(() => expect(params()).toMatchObject({ symbol: US, market: "US" }));
  first.unmount();
  await open("?symbol=TCS&market=US");
  await waitFor(() => expect(params()).not.toHaveProperty("market"));
  expect(params()).toMatchObject({ symbol: "TCS" });
});

it("offers the markets under More actions, for a phone", async () => {
  const { user } = await open();
  await picker();
  await press(user, screen.getByRole("button", { name: "More actions" }));
  await user.click(await screen.findByRole("menuitemradio", { name: /^United States/ }));
  await waitFor(() => expect(params()).toMatchObject({ market: "US" }));
});

it("lists each exchange with the services", async () => {
  const { user } = await open();
  await picker();
  await press(user, screen.getByRole("button", { name: /Prices|Live|Connect/ }));
  const list = within(await screen.findByRole("list", { name: "Markets" }));
  expect(list.getAllByRole("listitem").map((one) => one.textContent?.split(" ")[0])).toEqual([
    "NSEOpen",
    "BSEOpen",
    "NYSEMarket",
    "NASDAQMarket",
  ]);
});
