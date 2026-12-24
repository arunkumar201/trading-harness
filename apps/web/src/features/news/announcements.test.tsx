import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Announcement, AnnouncementsData } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { nseUrl } from "./event-text";
import { NewsPanel } from "./index";
import { useNewsSettings } from "./settings";

const item = (subject: string, extra: Partial<Announcement> = {}): Announcement => ({
  date: "2026-12-21",
  category: "Board Meeting",
  subject,
  attachment: null,
  ...extra,
});
const answer = (
  announcements: Announcement[],
  meta: Partial<AnnouncementsData["meta"]> = {},
): AnnouncementsData => ({
  symbol: "RELIANCE",
  announcements,
  meta: {
    source: "Test filings",
    as_of: "2026-12-22T00:00:00+05:30",
    synthetic: false,
    rejected: 0,
    issues: [],
    ...meta,
  },
});

async function open(getAnnouncements: HarnessApi["getAnnouncements"]) {
  const view = renderPanel(<NewsPanel />, { getAnnouncements });
  await view.user.click(screen.getByRole("radio", { name: "Announcements" }));
  return view;
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  useNewsSettings.setState({ stocks: "all" });
  usePreferences.setState({ ...usePreferences.getInitialState(), watchlist: [] }, true);
});

it("shows what the company on the chart told NSE, also for its BSE listing", async () => {
  usePreferences.setState({ symbol: "BSE:TCS" });
  const getAnnouncements = vi.fn<HarnessApi["getAnnouncements"]>(() =>
    Promise.resolve(answer([item("Results on Friday")])),
  );
  await open(getAnnouncements);
  const list = await screen.findByRole("region", {
    name: "Announcements by TCS and your watchlist",
  });
  expect(getAnnouncements).toHaveBeenCalledWith("TCS", expect.anything());
  for (const text of ["Results on Friday", "Board Meeting"]) {
    expect(within(list).getByText(text)).toBeVisible();
  }
  expect(within(list).getByRole("region", { name: "21 Dec 2026" })).toBeVisible();
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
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
  expect(await screen.findByText("No announcements by RELIANCE or your watchlist")).toBeVisible();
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
