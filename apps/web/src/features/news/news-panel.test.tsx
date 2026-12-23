import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import type { EventsData, WorldEvent } from "@/api/types";
import { renderPanel } from "@/test/render";
import { useIntents } from "@/workspace/preferences";

import { chatQuestion, quotable, safeUrl } from "./event-text";
import { NewsPanel } from "./index";

const event = (id: string, extra: Partial<WorldEvent> = {}): WorldEvent => ({
  id,
  title: `Title ${id}`,
  category: "news",
  severity: "low",
  country: "India",
  source: "Test Wire",
  url: `https://example.com/${id}`,
  occurred_at: "2026-12-22T05:00:00Z",
  ...extra,
});
const backend = (events: WorldEvent[], meta: Partial<EventsData["meta"]> = {}) => ({
  getEvents: () =>
    Promise.resolve({
      events,
      meta: { source: "WorldMonitor", as_of: null, health: "ok" as const, detail: null, ...meta },
    }),
});

afterEach(() => useIntents.setState({ chatDraft: null }));

it("shows the title, source, time, country and severity in words", async () => {
  renderPanel(<NewsPanel />, backend([event("a", { severity: "high" })]));
  const item = (await screen.findByText("Title a")).closest("li") as HTMLElement;
  for (const text of ["High", "News", "India", "Test Wire", "22 Dec, 10:30"]) {
    expect(within(item).getByText(text)).toBeVisible();
  }
  expect(screen.getByText("Working")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
});

it("has no sample badge when a real backend answers", async () => {
  renderPanel(<NewsPanel />, { kind: "api", ...backend([event("a")]) });
  await screen.findByText("Title a");
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
});

it("links only to https, in a new tab that can't reach back", async () => {
  renderPanel(
    <NewsPanel />,
    backend([
      event("safe"),
      event("bad", { url: "javascript:alert(1)" }),
      event("none", { url: null }),
    ]),
  );
  const link = await screen.findByRole("link");
  expect(screen.getAllByRole("link")).toEqual([link]);
  expect(link).toHaveAttribute("href", "https://example.com/safe");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
});

it("shows markup in a title as plain text", async () => {
  const title = `<img src=x onerror="alert(1)"> <b>Bold</b>`;
  const { container } = renderPanel(<NewsPanel />, backend([event("a", { title })]));
  expect(await screen.findByText(title)).toBeVisible();
  expect(container.querySelector("img, b")).toBeNull();
});

it("puts a question with the quoted title in the chat box", async () => {
  const { user } = renderPanel(<NewsPanel />, backend([event("a", { title: "Rates\ncut" })]));
  await user.click(await screen.findByRole("button", { name: "Ask in chat" }));
  expect(useIntents.getState().chatDraft?.text).toBe(chatQuestion("Rates cut"));
});

it("filters by category", async () => {
  const { user } = renderPanel(
    <NewsPanel />,
    backend([event("a"), event("b", { category: "cyber" })]),
  );
  await screen.findByText("Title a");
  await user.click(screen.getByRole("combobox", { name: "Category" }));
  await user.click(await screen.findByRole("option", { name: "Cyber" }));
  expect(screen.queryByText("Title a")).not.toBeInTheDocument();
  expect(screen.getByText("Title b")).toBeVisible();
  await user.click(screen.getByRole("combobox", { name: "Category" }));
  await user.click(await screen.findByRole("option", { name: "Disaster" }));
  await user.click(screen.getByRole("button", { name: "Show all categories" }));
  expect(screen.getByText("Title a")).toBeVisible();
});

it("says when WorldMonitor isn't connected, is down, or can't be asked", async () => {
  const off = renderPanel(
    <NewsPanel />,
    backend([], { health: "not_configured", detail: "Set WORLDMONITOR_URL." }),
  );
  expect(await screen.findByText("WorldMonitor isn't connected")).toBeVisible();
  expect(screen.getByText("Set WORLDMONITOR_URL.")).toBeVisible();
  off.unmount();

  const down = renderPanel(<NewsPanel />, backend([], { health: "down", detail: "Timed out." }));
  expect(await screen.findByText("News isn't coming through")).toBeVisible();
  expect(screen.getByText("Down")).toBeVisible();
  expect(screen.getByText("Timed out.")).toBeVisible();
  down.unmount();

  renderPanel(<NewsPanel />, {
    getEvents: () => Promise.reject(new ApiError("down", "The backend is down.")),
  });
  expect(await screen.findByText("The backend is down.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
});

describe("event text", () => {
  it("keeps only https links", () => {
    expect(safeUrl("https://example.com/a")).toBe("https://example.com/a");
    for (const url of [
      "http://example.com",
      "javascript:alert(1)",
      "data:text/html,x",
      "/a",
      "",
      null,
    ]) {
      expect(safeUrl(url)).toBeNull();
    }
  });

  it("makes one short line that stays inside its quotes", () => {
    expect(quotable('  One\r\n"two"\u2028\u202Ethree ')).toBe("One 'two' three");
    const long = quotable("a".repeat(500));
    expect([...long]).toHaveLength(200);
    expect(long.endsWith("…")).toBe(true);
  });
});

it("writes out the country code that the backend sends", async () => {
  renderPanel(<NewsPanel />, backend([event("a", { country: "IN" })]));
  expect(await screen.findByText("India")).toBeVisible();
});
