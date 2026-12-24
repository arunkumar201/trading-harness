import { screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AuditEntry, AuditPage } from "@/api/types";
import { renderPanel } from "@/test/render";

import { actorWords, userWords } from "./action-words";
import { AuditPanel } from "./index";

const entry = (seq: number, extra: Partial<AuditEntry> = {}): AuditEntry => ({
  seq,
  at: "2026-12-22T05:00:00Z",
  actor: "session:1a2b3c4d",
  action: "order.place",
  reason: null,
  limits_version: 1,
  trace_id: "trace-1",
  orders: [],
  ...extra,
});
const page = (from: number, to: number, next: number | null = null): AuditPage => ({
  entries: Array.from({ length: from - to + 1 }, (_, i) => entry(from - i)),
  next,
});
beforeEach(() => window.history.replaceState(null, "", "/"));

const bodyRows = () => screen.getAllByRole("row").slice(1);

it("says what was done, by whom, when and why, newest first", async () => {
  renderPanel(<AuditPanel />, {
    getAudit: async () => ({
      entries: [
        entry(3, { action: "trading.halted", reason: "Lunch", actor: "session:1a2b3c4d/chat" }),
        entry(2),
        entry(1, { action: "something.new", limits_version: null, trace_id: null }),
      ],
      next: null,
    }),
  });
  await screen.findByText("Stopped trading");
  const rows = bodyRows().map((row) => row.textContent);
  expect(rows[0]).toMatch(/22 Dec, 10:30.*Owner, through the chat.*Stopped trading.*Lunch/);
  expect(rows[1]).toMatch(/Owner.*Sent a paper order/);
  // The log's own names are for whoever asks for them.
  expect(rows.join()).not.toMatch(/session:|trace-1/);
  expect(rows[2]).toMatch(/something\.new/);
  expect(screen.getByText("Entries 1 to 3")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
});

it("names the integration that was turned off", async () => {
  renderPanel(<AuditPanel />, {
    getAudit: async () => ({
      entries: [entry(1, { action: "integration.off", integration: "Factor lab" })],
      next: null,
    }),
  });
  const what = await screen.findByText("Turned an integration off");
  expect(what.closest("tr")).toHaveTextContent("Factor lab");
});

it("says which stock and order an entry is about, with the order's id among the details", async () => {
  const order = { id: "o-1", symbol: "TCS", side: "BUY", quantity: 1200 } as const;
  renderPanel(<AuditPanel />, {
    getAudit: async () => ({
      entries: [
        entry(2, { orders: [order] }),
        entry(1, { action: "account.refresh", orders: Array.from({ length: 5 }, () => order) }),
      ],
      next: null,
    }),
  });
  await screen.findByText("Sent a paper order");
  const [placed, refreshed] = bodyRows();
  expect(placed).toHaveTextContent(/Buy 1,200 TCS/);
  expect(placed).not.toHaveTextContent("o-1");
  expect(refreshed).toHaveTextContent(/and 2 more/);
  screen.getByRole("checkbox", { name: "Technical details" }).click();
  await waitFor(() => expect(bodyRows()[0]).toHaveTextContent("order o-1"));
});

it("loads older entries, and keeps the list when that fails", async () => {
  const getAudit = vi
    .fn<HarnessApi["getAudit"]>()
    .mockResolvedValueOnce(page(6, 4, 4))
    .mockRejectedValueOnce(new ApiError("unavailable", "Down"))
    .mockResolvedValueOnce(page(3, 1));
  const { user } = renderPanel(<AuditPanel />, { getAudit });
  await user.click(await screen.findByRole("button", { name: "Show older" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Older entries did not load.");
  expect(bodyRows()).toHaveLength(3);
  await user.click(screen.getByRole("button", { name: "Show older" }));
  await waitFor(() => expect(bodyRows()).toHaveLength(6));
  expect(getAudit.mock.calls.map(([before]) => before)).toEqual([null, 4, 4]);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("draws only the rows in view of a long log", async () => {
  // jsdom has no layout, and the list draws only what fits.
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  renderPanel(<AuditPanel />, { getAudit: async () => page(1000, 1) });
  const table = await screen.findByRole("table");
  expect(table).toHaveAttribute("aria-rowcount", "1001");
  await waitFor(() => expect(bodyRows().length).toBeGreaterThan(1));
  expect(bodyRows().length).toBeLessThan(40);
  expect(bodyRows()[0]).toHaveAttribute("aria-rowindex", "2");
});

it("has loading, empty and error states", async () => {
  const getAudit = vi
    .fn<HarnessApi["getAudit"]>()
    .mockRejectedValueOnce(new ApiError("unavailable", "The database can't be reached."))
    .mockResolvedValue({ entries: [], next: null });
  const { user } = renderPanel(<AuditPanel />, { getAudit });
  expect(screen.getByRole("status")).toHaveTextContent("Loading the activity");
  expect(await screen.findByRole("alert")).toHaveTextContent("The database can't be reached.");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No activity yet")).toBeVisible();
});

it("names whoever did it in words", () => {
  expect(actorWords("session:asha:1a2b3c4d")).toBe("asha");
  expect(actorWords("session:asha:1a2b3c4d/chat")).toBe("asha, through the chat");
  expect(actorWords("session:1a2b3c4d")).toBe("Owner");
  expect(actorWords("system")).toBe("The app");
  expect(actorWords("anonymous:asha")).toBe("Someone who gave the name asha");
  expect(actorWords("robot:9")).toBe("robot:9");
});

it("shows one kind of activity, and the log's own words when asked, and keeps both in the address", async () => {
  const { user } = renderPanel(<AuditPanel />, {
    // The backend looks through the whole log for a kind, not only what is loaded here.
    getAudit: async (_before, { kind: asked } = {}) =>
      asked === undefined
        ? page(3, 1)
        : {
            entries: asked === "people" ? [entry(2, { action: "session.login" })] : [],
            next: null,
          },
  });
  const kind = await screen.findByRole("combobox", { name: "Kind of activity" });
  expect(bodyRows()).toHaveLength(3);
  await user.click(kind);
  await user.click(await screen.findByRole("option", { name: "Sign-ins and users" }));
  await waitFor(() => expect(bodyRows()).toHaveLength(1));
  expect(bodyRows()[0]).toHaveTextContent("Signed in");
  expect(screen.getByText("1 found")).toBeVisible();
  await user.click(screen.getByRole("checkbox", { name: "Technical details" }));
  expect(bodyRows()[0]).toHaveTextContent("2, session.login, session:1a2b3c4d");
  await waitFor(() =>
    expect(window.location.search).toBe("?activity=people&activity_details=true"),
  );
  await user.click(kind);
  await user.click(await screen.findByRole("option", { name: "Stops and limits" }));
  expect(await screen.findByText(/^Nothing of this kind/)).toBeVisible();
});

it("says which user a change was made to, and what changed", () => {
  const change = { role_before: "viewer", role_after: "trader", done: ["new_password" as const] };
  const by = { actor: "session:asha:1a2b3c4d", action: "user.change", user: "ravi" };
  expect(userWords(entry(1, { ...by, user_change: change }))).toBe(
    "ravi: role from viewer to trader, new password",
  );
  // Someone who is no admin gets the name alone.
  expect(userWords(entry(1, { ...by, user_change: null }))).toBe("ravi");
  // Who did it says it already.
  expect(userWords(entry(1, { ...by, user: "asha" }))).toBeNull();
});

it("searches the whole log by person and by day", async () => {
  const getAudit = vi.fn<HarnessApi["getAudit"]>(async (_before, { person } = {}) =>
    person ? { entries: [], next: null } : page(3, 1),
  );
  const { user } = renderPanel(<AuditPanel />, { getAudit });
  await user.type(await screen.findByRole("textbox", { name: "Person" }), "ravi");
  expect(await screen.findByText("No activity fits this search")).toBeVisible();
  expect(getAudit.mock.lastCall?.[1]).toMatchObject({ person: "ravi", since: "", until: "" });
  await waitFor(() => expect(window.location.search).toContain("activity_person=ravi"));
  await user.click(screen.getByRole("button", { name: "Clear search" }));
  await waitFor(() => expect(bodyRows()).toHaveLength(3));
});
