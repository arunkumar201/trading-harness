import { act, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { NewsPanel } from "./index";

const sample = () => createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
const params = () => Object.fromEntries(new URLSearchParams(window.location.search));

function openAt(search: string) {
  window.history.replaceState(null, "", `/${search}`);
  return renderPanel(<NewsPanel />, sample());
}

beforeEach(() => usePreferences.setState(usePreferences.getInitialState(), true));

it("opens the view and the filter of the address", async () => {
  openAt("?news=impacts&news_stocks=one");
  expect(screen.getByRole("radio", { name: "Stock impacts" })).toBeChecked();
  expect(screen.getByRole("combobox", { name: "Stocks" })).toHaveTextContent("Only RELIANCE");
});

it("opens the category of the address, and forgets it with all of them", async () => {
  const { user } = openAt("?news_category=economic");
  const category = await screen.findByRole("combobox", { name: "Category" });
  expect(category).toHaveTextContent("Economy");
  const entries = window.history.length;
  await user.click(category);
  await user.click(await screen.findByRole("option", { name: "All categories" }));
  await waitFor(() => expect(params()).toEqual({}));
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
  expect(screen.getByRole("radio", { name: "Headlines" })).toBeChecked();
});

it("falls back for values it doesn't know", async () => {
  openAt("?news=__proto__&news_category=toString&news_stocks=%3Cb%3E");
  expect(screen.getByRole("radio", { name: "Headlines" })).toBeChecked();
  expect(await screen.findByRole("combobox", { name: "Category" })).toHaveTextContent(
    "All categories",
  );
});
