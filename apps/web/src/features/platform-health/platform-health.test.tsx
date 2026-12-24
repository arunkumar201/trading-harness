import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { PlatformJob, PlatformJobs } from "@/api/types";
import { renderPanel, signedInAsOperator } from "@/test/render";

import { PlatformHealth } from ".";

const job = (key: string, extra: Partial<PlatformJob> = {}): PlatformJob => ({
  key,
  kind: "nse_daily",
  status: "failed",
  attempts: 5,
  max_attempts: 5,
  cancel_requested: false,
  error: "The file was not there.",
  run_after: "2026-12-24T03:00:00Z",
  created_at: "2026-12-24T03:00:00Z",
  updated_at: "2026-12-24T03:00:00Z",
  ...extra,
});
const page = (jobs: PlatformJob[], total = jobs.length): PlatformJobs => ({
  jobs,
  total,
  counts: { queued: 1, running: 0, done: 7, failed: jobs.length, cancelled: 0 },
  kinds: ["nse_daily"],
});
const at = (query: string) => window.history.replaceState(null, "", `/?${query}`);

beforeEach(() => at(""));

it("says in words what needs a look, and leads to it", async () => {
  const { user } = renderPanel(<PlatformHealth />, {
    getPlatformHealth: async () => ({
      at: "2026-12-24T03:00:00Z",
      parts: [
        { name: "database", level: "ok", detail: "Answered in 1 ms." },
        { name: "jobs", level: "warning", detail: "1 failed, 0 waiting, 0 running." },
      ],
      processes: [
        { process: "worker", level: "down", instances: 0, heard_at: "2026-12-24T02:00:00Z" },
      ],
    }),
    listJobs: async () => page([]),
  });
  const row = within(await screen.findByRole("row", { name: /Background jobs/ }));
  expect(row.getByText("Needs a look")).toBeVisible();
  expect(screen.getByRole("row", { name: /Process: worker Down/ })).toBeVisible();
  await user.click(row.getByRole("button", { name: "Background jobs" }));
  await waitFor(() => expect(window.location.search).toContain("health_tab=jobs"));
});

it("asks before it runs a job again, and keeps the question open after a refusal", async () => {
  at("health_tab=jobs&health_status=failed");
  const retryJob = vi
    .fn<HarnessApi["retryJob"]>()
    .mockRejectedValueOnce(new ApiError("conflict", "Someone was faster.", 409))
    .mockResolvedValue(job("nse:1", { status: "queued" }));
  const listJobs = vi.fn<HarnessApi["listJobs"]>(async () => page([job("nse:1")], 120));
  const { user } = renderPanel(<PlatformHealth />, {
    ...signedInAsOperator(),
    listJobs,
    retryJob,
  });
  await user.click(await screen.findByRole("button", { name: "Run again nse:1" }));
  expect(listJobs).toHaveBeenCalledWith(
    { status: "failed", kind: null, offset: 0, limit: 50 },
    expect.anything(),
  );
  expect(retryJob).not.toHaveBeenCalled();
  const dialog = within(screen.getByRole("dialog", { name: "Run this job again?" }));
  await user.click(dialog.getByRole("button", { name: "Run it again" }));
  expect(await dialog.findByText("Someone was faster.")).toBeVisible();
  await user.click(dialog.getByRole("button", { name: "Run it again" }));
  expect(await screen.findByText("nse:1 is waiting to run again.")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Older" }));
  await waitFor(() =>
    expect(listJobs).toHaveBeenLastCalledWith(
      expect.objectContaining({ offset: 50 }),
      expect.anything(),
    ),
  );
});

it("says when nothing failed, and tells a missing Redis from an error", async () => {
  at("health_tab=jobs&health_status=failed");
  const { unmount } = renderPanel(<PlatformHealth />, { listJobs: async () => page([]) });
  expect(await screen.findByText("No failed jobs")).toBeVisible();
  unmount();
  at("health_tab=events");
  renderPanel(<PlatformHealth />, {
    getPlatformEvents: async () => ({
      relay: "not_configured",
      detail: "Redis is not set up. 2 events wait in the database. None is lost.",
      waiting: 2,
      lag_seconds: 0,
      events: [],
    }),
  });
  expect(await screen.findByText(/Redis is not set up/)).toBeVisible();
  expect(screen.getByText("Not set up")).toBeVisible();
});

it("shows how old the last backup is and how to take one", async () => {
  at("health_tab=backups");
  renderPanel(<PlatformHealth />, {
    getBackups: async () => ({
      level: "warning",
      detail: "The last backup is more than a day old.",
      archiving: true,
      last_archived_at: "2026-12-24T03:00:00Z",
      last_failed_at: null,
      failed_count: 0,
      runs: [{ stamp: "20261222T000000Z", finished_at: "2026-12-22T00:00:00Z", size_bytes: 1 }],
    }),
  });
  expect(await screen.findByText("The last backup is more than a day old.")).toBeVisible();
  expect(screen.getByRole("row", { name: /20261222T000000Z .* 1 MB/ })).toBeVisible();
});
