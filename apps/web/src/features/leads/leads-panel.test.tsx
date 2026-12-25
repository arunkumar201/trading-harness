import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { Lead, Leads } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { LeadsPanel } from "./index";

const makeLead = (symbol: string, extra: Partial<Lead> = {}): Lead => ({
  instrument_id: `NSE:${symbol}`,
  symbol,
  name: `${symbol} Limited`,
  rank: 1,
  rules: ["breakout"],
  reasons: ["Closed over its highest price of the 20 days before."],
  against: ["It has already risen for several days."],
  close: "1250.50",
  invalid_below: "1175.25",
  sources: [],
  ...extra,
});
const makeDay = (extra: Partial<Leads> = {}): Leads => ({
  day: "2026-12-22",
  synthetic: false,
  recorded_at: "2026-12-22T13:00:00Z",
  unlisted_day: null,
  leads: [makeLead("AAA")],
  issues: [],
  ...extra,
});
const show = (day: Leads) => renderPanel(<LeadsPanel />, { getLeads: () => Promise.resolve(day) });

const initial = usePreferences.getState();
afterEach(() => usePreferences.setState(initial, true));

it("shows why a stock is listed, what speaks against it and what proves it wrong", async () => {
  show(makeDay());
  const card = await screen.findByRole("article", { name: "AAA" });
  expect(card).toHaveTextContent("AAA Limited");
  expect(within(card).getByRole("list", { name: "Reasons" })).toHaveTextContent(
    "Closed over its highest price of the 20 days before.",
  );
  expect(within(card).getByRole("list", { name: "What speaks against it" })).toHaveTextContent(
    "It has already risen for several days.",
  );
  expect(card).toHaveTextContent("A price under ₹1,175.25");
  expect(card).toHaveTextContent("₹1,250.50 at the close of 22 Dec 2026");
});

it("says from which day the prices are, with leads and without", async () => {
  const { unmount } = show(makeDay());
  expect(await screen.findByText("Prices of 22 Dec 2026")).toBeVisible();
  unmount();
  show(makeDay({ leads: [] }));
  expect(await screen.findByText("Prices of 22 Dec 2026")).toBeVisible();
  expect(screen.getByText("No leads that day")).toBeVisible();
});

it("says so when the list shown is older than the newest prices", async () => {
  show(makeDay({ unlisted_day: "2026-12-23" }));
  expect(await screen.findByText(/This is an older list/)).toHaveTextContent("23 Dec 2026");
});

it("tells a day without leads from having no list at all", async () => {
  show(makeDay({ day: null, leads: [], recorded_at: null }));
  expect(await screen.findByText("No list is saved yet")).toBeVisible();
  expect(screen.queryByText("No leads that day")).not.toBeInTheDocument();
});

it("marks sample data, and only that", async () => {
  const { unmount } = show(makeDay({ synthetic: true }));
  expect(await screen.findByText("Sample data")).toBeVisible();
  unmount();
  show(makeDay());
  await screen.findByRole("article");
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
});

it("opens the chart of the listing that the lead is about", async () => {
  const bse = makeLead("BBB", { instrument_id: "BSE:BBB" });
  const { user } = show(makeDay({ leads: [makeLead("AAA"), bse] }));
  await user.click(await screen.findByRole("button", { name: "Open chart of AAA" }));
  expect(usePreferences.getState().symbol).toBe("AAA");
  await user.click(screen.getByRole("button", { name: "Open chart of BBB BSE" }));
  expect(usePreferences.getState().symbol).toBe("BSE:BBB");
});

it("links a source only to an https address, and shows its title as plain text", async () => {
  const sources = [
    { title: "Filing <b>one</b>", url: "https://example.com/one" },
    { title: "Script", url: "javascript:alert(1)" },
    { title: "Plain", url: "http://example.com/two" },
    { title: "Daily prices", url: null },
  ];
  show(makeDay({ leads: [makeLead("AAA", { sources })] }));
  const list = await screen.findByRole("list", { name: "Sources" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(4);
  const link = within(list).getByRole("link");
  expect(link).toHaveTextContent("Filing <b>one</b>");
  expect(link).toHaveAttribute("href", "https://example.com/one");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
});

it("says which stocks were left out", async () => {
  const issue = "CCC was left out: a day is missing from its prices.";
  show(makeDay({ issues: [issue] }));
  expect(await screen.findByText(issue)).toBeVisible();
});

it("offers another try when loading fails", async () => {
  const getLeads = vi
    .fn<HarnessApi["getLeads"]>()
    .mockRejectedValueOnce(new ApiError("down", "The backend is down."))
    .mockResolvedValueOnce(makeDay());
  const { user } = renderPanel(<LeadsPanel />, { getLeads });
  expect(await screen.findByText("The backend is down.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("article", { name: "AAA" })).toBeVisible();
});

it("works on the sample backend, and never tells anyone to buy or sell", async () => {
  const { user, container } = renderPanel(<LeadsPanel />, testApi());
  expect(await screen.findAllByRole("article")).toHaveLength(3);
  const advice = /\b(buy|sell|bought|sold|target)\b/i;
  expect(container).not.toHaveTextContent(advice);
  await user.click(screen.getByRole("button", { name: "Past leads" }));
  await waitFor(() => expect(screen.getByRole("table")).toBeVisible());
  expect(screen.getByText("Sample data")).toBeVisible();
  expect(container).not.toHaveTextContent(advice);
});

it("turns the evening e-mail on for yourself, where mail can be sent", async () => {
  const off = {
    on: false,
    when_empty: false,
    available: true,
    email: "me@example.com",
    last: null,
  };
  const setLeadMessages = vi.fn(() => Promise.resolve({ ...off, on: true }));
  const { user } = renderPanel(<LeadsPanel />, {
    getLeads: () => Promise.resolve(makeDay()),
    getLeadMessages: () => Promise.resolve(off),
    setLeadMessages,
  });
  await user.click(await screen.findByRole("switch", { name: "E-mail me the evening list" }));
  expect(setLeadMessages).toHaveBeenCalledWith({ on: true, when_empty: false });
  expect(await screen.findByRole("switch", { name: "Also on days with no lead" })).toBeVisible();
});
