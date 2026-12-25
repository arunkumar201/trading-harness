import { act, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AnnouncementFeed, FeedAnnouncement } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { nseUrl } from "./event-text";
import { NewsPanel } from "./index";
import { useNewsSettings } from "./settings";

const item = (subject: string, extra: Partial<FeedAnnouncement> = {}): FeedAnnouncement => ({
  symbol: "RELIANCE",
  date: "2026-12-21",
  category: "Board Meeting",
  subject,
  attachment: null,
  ...extra,
});
const answer = (
  announcements: FeedAnnouncement[],
  meta: Partial<AnnouncementFeed["meta"]> = {},
): AnnouncementFeed => ({
  more: false,
  announcements,
  meta: {
    source: "Test filings",
    as_of: "2026-12-22T00:00:00+05:30",
    synthetic: false,
    rejected: 0,
    loaded: true,
    issues: [],
    ...meta,
  },
});

async function open(getAnnouncementFeed: HarnessApi["getAnnouncementFeed"]) {
  const view = renderPanel(<NewsPanel />, { getAnnouncementFeed });
  await view.user.click(screen.getByRole("radio", { name: "Announcements" }));
  return view;
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  useNewsSettings.setState({ stocks: "all" });
  usePreferences.setState({ ...usePreferences.getInitialState(), watchlist: [] }, true);
});

afterEach(() => void vi.useRealTimers());

it("asks for new announcements every two minutes", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const getAnnouncementFeed = vi
    .fn<HarnessApi["getAnnouncementFeed"]>()
    .mockResolvedValueOnce(answer([item("Results on Friday")]))
    .mockResolvedValue(answer([item("Wins a contract"), item("Results on Friday")]));
  await open(getAnnouncementFeed);
  expect(await screen.findByText("Results on Friday")).toBeVisible();
  await act(() => vi.advanceTimersByTimeAsync(110_000));
  expect(screen.queryByText("Wins a contract")).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(15_000));
  expect(await screen.findByText("Wins a contract")).toBeVisible();
});

it("says when no announcements are loaded, and blames no company", async () => {
  const issues = ["No company announcements are loaded yet."];
  await open(() => Promise.resolve(answer([], { loaded: false, issues })));
  expect(await screen.findByText("Announcements are not loaded")).toBeVisible();
  expect(screen.queryByText(/No announcements by/)).toBeNull();
});

it("shows what every company told NSE, and only the one on the chart when asked", async () => {
  usePreferences.setState({ symbol: "BSE:TCS" });
  const getAnnouncementFeed = vi.fn<HarnessApi["getAnnouncementFeed"]>(() =>
    Promise.resolve({ ...answer([item("Results on Friday")]), more: true }),
  );
  const { user } = await open(getAnnouncementFeed);
  const list = await screen.findByRole("region", { name: "Announcements by all companies" });
  expect(getAnnouncementFeed).toHaveBeenCalledWith(null, expect.anything());
  for (const text of ["Results on Friday", "Board Meeting"]) {
    expect(within(list).getByText(text)).toBeVisible();
  }
  expect(within(list).getByRole("region", { name: "21 Dec 2026" })).toBeVisible();
  expect(within(list).getByText(/^Only the newest announcements are here/)).toBeVisible();
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();

  await user.click(screen.getByRole("combobox", { name: "Stocks" }));
  await user.click(await screen.findByRole("option", { name: "Only TCS" }));
  await screen.findByRole("region", { name: "Announcements by TCS" });
  expect(getAnnouncementFeed).toHaveBeenLastCalledWith(["TCS"], expect.anything());
});

it("shows outside text as text, and links only to NSE", async () => {
  const markup = `<img src=x onerror="alert(1)"> [here](https://evil.example)`;
  const { container } = await open(() =>
    Promise.resolve(
      answer([
        item(markup, { category: "<b>Bold</b>", attachment: "https://evil.example/a.pdf" }),
        item("Real file", { attachment: "https://nsearchives.nseindia.com/corporate/a.pdf" }),
      ]),
    ),
  );
  expect(await screen.findByText(markup)).toBeVisible();
  expect(screen.getByText("<b>Bold</b>")).toBeVisible();
  expect(container.querySelector("img, b")).toBeNull();
  const link = screen.getByRole("link");
  expect(link).toHaveAttribute("href", "https://nsearchives.nseindia.com/corporate/a.pdf");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(link).toHaveAccessibleName(/Real file/);
});

it("marks sample data and says what is wrong with it", async () => {
  await open(() => Promise.resolve(answer([], { synthetic: true, issues: ["Made up."] })));
  expect(await screen.findByText("No announcements by any company")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
  expect(screen.getByText("Made up.")).toBeVisible();
});

it("offers to try again after an error", async () => {
  await open(() => Promise.reject(new ApiError("tool_error", "The file can't be read.")));
  expect(await screen.findByRole("alert")).toHaveTextContent("The file can't be read.");
  expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
});

it("knows NSE's own https addresses from look-alikes", () => {
  const good = "https://www.nseindia.com/a.pdf";
  expect(nseUrl(good)).toBe(good);
  expect(nseUrl("https://nseindia.com/a")).toBe("https://nseindia.com/a");
  for (const url of [
    "http://www.nseindia.com/a.pdf",
    "https://nseindia.com.evil.example/a",
    "https://evilnseindia.com/a",
    "https://nseindia.com@evil.example/a",
    "https://me@nseindia.com/a",
    "https://nseindia.com:8443/a",
    "https://evil.example/https://nseindia.com/",
    "javascript:alert(1)//nseindia.com/",
    null,
  ]) {
    expect(nseUrl(url)).toBeNull();
  }
});
