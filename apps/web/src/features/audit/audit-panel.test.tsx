import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AuditEntry, AuditPage } from "@/api/types";
import { renderPanel } from "@/test/render";

import { AuditPanel } from "./index";

const entry = (seq: number, extra: Partial<AuditEntry> = {}): AuditEntry => ({
  seq,
  at: "2026-12-22T05:00:00Z",
  actor: "session:1a2b3c4d",
  action: "order.place",
  reason: null,
  limits_version: 1,
  trace_id: "trace-1",
  ...extra,
});
const page = (from: number, to: number, next: number | null = null): AuditPage => ({
  entries: Array.from({ length: from - to + 1 }, (_, i) => entry(from - i)),
  next,
});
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
  await screen.findByText("Trading stopped");
  const rows = bodyRows().map((row) => row.textContent);
  expect(rows[0]).toMatch(/22 Dec, 10:30.*Trading stopped.*Lunch.*session:1a2b3c4d\/chat/);
  expect(rows[1]).toMatch(/Order sent.*trace-1/);
  expect(rows[2]).toMatch(/something\.new/);
  expect(screen.getByText("Entries 1 to 3")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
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
  expect(screen.getByRole("status")).toHaveTextContent("Loading the audit log");
  expect(await screen.findByRole("alert")).toHaveTextContent("The database can't be reached.");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Nothing in the log yet")).toBeVisible();
});
