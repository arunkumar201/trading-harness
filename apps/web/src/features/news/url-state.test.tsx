import { act, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { NewsPanel } from "./index";
import { useNewsSettings } from "./settings";

const sample = () => createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
const params = () => Object.fromEntries(new URLSearchParams(window.location.search));

function openAt(search: string) {
  window.history.replaceState(null, "", `/${search}`);
  return renderPanel(<NewsPanel />, sample());
}

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useNewsSettings.setState({ stocks: "all" });
});

it("opens the view and the filter of the address", async () => {
  openAt("?news=impacts&news_stocks=one");
  expect(screen.getByRole("radio", { name: "Stock impacts" })).toBeChecked();
  expect(screen.getByRole("combobox", { name: "Stocks" })).toHaveTextContent("Only RELIANCE");
});

it("opens the category of the address, and forgets it with all of them", async () => {
  const { user } = openAt("?news=headlines&news_category=economic");
  const category = await screen.findByRole("combobox", { name: "Category" });
  expect(category).toHaveTextContent("Economy");
  const entries = window.history.length;
  await user.click(category);
  await user.click(await screen.findByRole("option", { name: "All categories" }));
  await waitFor(() => expect(params()).toEqual({ news: "headlines" }));
  expect(window.history.length).toBe(entries);
});

it("goes back to the view before", async () => {
  const { user } = openAt("");
  await user.click(screen.getByRole("radio", { name: "Announcements" }));
  await waitFor(() => expect(params()).toEqual({ news: "announcements" }));
  await act(async () => {
    const moved = new Promise((done) => window.addEventListener("popstate", done, { once: true }));
    window.history.back();
    await moved;
  });
  expect(screen.getByRole("radio", { name: "All" })).toBeChecked();
});

it("falls back for values it doesn't know", async () => {
  openAt("?news=__proto__&news_category=toString&news_stocks=%3Cb%3E");
  expect(screen.getByRole("radio", { name: "All" })).toBeChecked();
  expect(screen.getByRole("combobox", { name: "Stocks" })).toHaveTextContent("All stocks");
});

it("opens the country of the address, and changes it there", async () => {
  const { user } = openAt("?news=headlines&news_country=IN");
  const country = await screen.findByRole("combobox", { name: "Country" });
  expect(country).toHaveTextContent("India");
  expect(await screen.findByText(/Cyclone watch issued/)).toBeVisible();
  expect(screen.queryByText(/Crude oil slips/)).toBeNull();
  await user.click(country);
  await user.click(await screen.findByRole("option", { name: "United States" }));
  await waitFor(() => expect(params()).toEqual({ news: "headlines", news_country: "US" }));
  await user.click(await screen.findByRole("button", { name: "Show all news" }));
  await waitFor(() => expect(params()).toEqual({ news: "headlines" }));
});

it("opens the severity and the sector of the address", async () => {
  openAt("?news=headlines&news_severity=high&news_stocks=sector:Banks");
  expect(await screen.findByRole("combobox", { name: "Severity" })).toHaveTextContent("High");
  expect(screen.getByRole("combobox", { name: "Stocks" })).toHaveTextContent("Banks");
});

it("lets the address win over the stocks that this browser remembers", () => {
  useNewsSettings.setState({ stocks: "watchlist" });
  openAt("?news_stocks=all");
  expect(screen.getByRole("combobox", { name: "Stocks" })).toHaveTextContent("All stocks");
});
