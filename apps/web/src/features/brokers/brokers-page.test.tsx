import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { Broker } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { BrokersPage } from "./brokers-page";

/** The sample's own brokers, for someone with a role. */
function brokersOf(api: HarnessApi): Partial<HarnessApi> {
  const { listBrokers, connectBroker, finishBrokerLogin, disconnectBroker, getBrokerPortfolio } =
    api;
  return { listBrokers, connectBroker, finishBrokerLogin, disconnectBroker, getBrokerPortfolio };
}
const show = (methods: Partial<HarnessApi> = {}) =>
  renderPanel(<BrokersPage />, {
    ...signedInAs("trader"),
    ...brokersOf(testApi()),
    ...methods,
  });
const card = async (name: string) => within(await screen.findByRole("article", { name }));
const INDIA = "Practice broker (India)";
const CURRENCIES = "Practice broker (currencies)";

const broker = (more: Partial<Broker> = {}): Broker => ({
  id: "practice",
  title: INDIA,
  sample: true,
  markets: ["NSE"],
  currencies: ["INR"],
  notice: "A pretend broker.",
  state: "not_connected",
  account_label: null,
  connected_at: null,
  expires_at: null,
  ...more,
});

it("puts India first, with what to read before connecting", async () => {
  show();
  const india = await card(INDIA);
  expect(india.getByText("Not connected")).toBeVisible();
  expect(india.getByText(/A pretend broker inside this app/)).toBeVisible();
  expect(screen.getAllByRole("heading").map(({ textContent }) => textContent)).toEqual([
    "India",
    expect.stringContaining(INDIA),
    "International and currencies",
    expect.stringContaining("US shares"),
    expect.stringContaining("currencies"),
  ]);
});

it("connects through the practice login and shows each amount in its own currency", async () => {
  const finishBrokerLogin = vi.fn<HarnessApi["finishBrokerLogin"]>();
  const api = testApi();
  finishBrokerLogin.mockImplementation(api.finishBrokerLogin);
  const { user } = show({ ...brokersOf(api), finishBrokerLogin });
  const own = await card(CURRENCIES);
  await user.click(own.getByRole("button", { name: "Connect" }));
  const dialog = within(await screen.findByRole("alertdialog", { name: /^Practice login/ }));
  expect(dialog.getByText(/not a real broker, and there is no password/)).toBeVisible();
  expect(finishBrokerLogin).not.toHaveBeenCalled();
  await user.click(dialog.getByRole("button", { name: "Allow" }));

  const table = within(await own.findByRole("table", { name: `Holdings at ${CURRENCIES}` }));
  expect(finishBrokerLogin).toHaveBeenCalledExactlyOnceWith("practice-currency", {
    state: expect.any(String),
    code: "practice",
  });
  expect(screen.queryByRole("alertdialog")).toBeNull();
  await waitFor(() => expect(own.getByText("Connected.")).toHaveFocus());
  expect(own.getByText(/Made-up practice data/)).toBeVisible();
  const short = within(table.getByRole("row", { name: /EURINR/ }));
  expect(short.getByText("Short")).toBeVisible();
  expect(short.getByText("-₹91,650.00")).toBeVisible();
  expect(short.getByText("+₹450.00")).toBeVisible();
  const dollars = within(table.getByRole("row", { name: /EURUSD/ }));
  expect(dollars.queryByText("Short")).toBeNull();
  expect(dollars.getByText("$1.085")).toBeVisible();
  expect(dollars.getByText("-$6.00")).toBeVisible();
  expect(own.getByText("₹50,000.00")).toBeVisible();
  expect(own.getByText("$0.00")).toBeVisible();

  await user.click(own.getByRole("button", { name: "Disconnect" }));
  expect(await own.findByText(/^Disconnected/)).toHaveFocus();
  expect(own.queryByRole("table")).toBeNull();
  expect(own.getByRole("button", { name: "Connect" })).toBeVisible();
});

it("changes nothing when the practice login is cancelled", async () => {
  const { user } = show();
  const own = await card(INDIA);
  await user.click(own.getByRole("button", { name: "Connect" }));
  await user.click(await screen.findByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(await own.findByText("Waiting for the login")).toBeVisible();
  await waitFor(() => expect(own.getByRole("button", { name: "Connect" })).toHaveFocus());
});

it("says in the login why it did not go through", async () => {
  const { user } = show({
    finishBrokerLogin: () =>
      Promise.reject(new ApiError("conflict", "This login ran out or was used.", 409)),
  });
  await user.click((await card(INDIA)).getByRole("button", { name: "Connect" }));
  await user.click(await screen.findByRole("button", { name: "Allow" }));
  const dialog = within(screen.getByRole("alertdialog"));
  expect(await dialog.findByRole("alert")).toHaveTextContent("This login ran out or was used.");
});

it("asks to sign in again when the sign-in is not a recent one", async () => {
  const api = testApi();
  const connectBroker = vi
    .fn(api.connectBroker)
    .mockRejectedValueOnce(new ApiError("fresh_login_required", "Sign in again.", 403));
  const signIn = vi.fn(async () => {});
  const { user } = show({ ...brokersOf(api), connectBroker, signIn });
  const own = await card(INDIA);
  await user.click(own.getByRole("button", { name: "Connect" }));
  await user.type(await own.findByLabelText("Your password"), "correct horse");
  await user.click(own.getByRole("button", { name: "Sign in again" }));
  expect(await own.findByText(/press the button once more/)).toBeVisible();
  expect(signIn).toHaveBeenCalledOnce();
  await user.click(own.getByRole("button", { name: "Connect" }));
  expect(await screen.findByRole("alertdialog")).toBeVisible();
});

it("asks for the login of today, and reads nothing before it", async () => {
  const getBrokerPortfolio = vi.fn<HarnessApi["getBrokerPortfolio"]>();
  const ended = broker({ state: "login_needed", expires_at: "2026-12-24T00:30:00Z" });
  show({ listBrokers: async () => [ended], getBrokerPortfolio });
  const own = await card(INDIA);
  expect(own.getByRole("button", { name: "Log in for today" })).toBeEnabled();
  expect(own.getByRole("button", { name: "Disconnect" })).toBeEnabled();
  expect(own.getByText(/ended 24 Dec, 06:00/)).toBeVisible();
  expect(getBrokerPortfolio).not.toHaveBeenCalled();
});

it("lets a viewer look and change nothing", async () => {
  show(signedInAs("viewer"));
  expect(await screen.findByText(/Connecting a broker needs a trader/)).toBeVisible();
  expect(await card(INDIA)).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
});

it("never follows a login address, which no practice broker has", async () => {
  const { user } = show({
    connectBroker: async () => ({ state: "s1", login_url: "https://broker.example/login" }),
  });
  const own = await card(INDIA);
  await user.click(own.getByRole("button", { name: "Connect" }));
  expect(await own.findByRole("alert")).toHaveTextContent("can’t open that broker’s own login");
  expect(screen.queryByRole("alertdialog")).toBeNull();
});
