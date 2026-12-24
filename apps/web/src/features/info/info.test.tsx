import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { GuideData, StatusData } from "@/api/types";
import { GuideBar } from "@/features/guide";
import { LEGAL } from "@/features/legal/texts";
import { renderPanel, signedInAs } from "@/test/render";

import { InfoScreen, isPublicPath } from ".";

afterEach(() => history.replaceState(null, "", "/"));

const GUIDE: GuideData = {
  hidden: false,
  workspace: [
    { key: "people", done: true },
    { key: "limits", done: false },
    { key: "prices", done: false },
  ],
  you: [{ key: "watchlist", done: false }],
};
const STATUS: StatusData = {
  overall: "limited",
  checked_at: "2026-12-24T05:00:00Z",
  parts: [
    { key: "app", title: "The app", state: "ok", detail: "It answers." },
    { key: "work", title: "Background work", state: "limited", detail: "1 job has waited." },
  ],
  data: [
    {
      key: "daily",
      title: "Daily prices",
      state: "late",
      as_of: "2026-12-22",
      at: null,
      detail: "The session of 23 December is missing.",
    },
  ],
};

const show = (path: string, methods: Partial<HarnessApi> = {}) =>
  renderPanel(<InfoScreen path={path} />, { ...signedInAs("admin"), ...methods });

it("lists the first steps with what is done, and opens the place of one", async () => {
  const { user } = show("/start", { getGuide: async () => GUIDE });
  // A step that the app works without doesn't count.
  expect(await screen.findByText("1 of 3 done.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Open the limits" }));
  expect(location.pathname + location.search).toBe("/?panel=admin");
});

it("shows the next step in the workspace until it is closed", async () => {
  let hidden = false;
  const hideGuide = vi.fn(async (next: boolean) => {
    hidden = next;
    return { ...GUIDE, hidden };
  });
  const { user } = renderPanel(<GuideBar />, {
    getGuide: async () => ({ ...GUIDE, hidden }),
    hideGuide,
  });
  const bar = await screen.findByRole("region", { name: "First steps" });
  expect(bar).toHaveTextContent("1 of 3 done. Next: Set your own risk limits.");
  await user.click(within(bar).getByRole("button", { name: "Close the first steps" }));
  await waitFor(() => expect(bar).not.toBeInTheDocument());
  expect(hideGuide).toHaveBeenCalledExactlyOnceWith(true);
});

it("puts what is wrong first on the status page", async () => {
  show("/status", { getStatus: async () => STATUS });
  expect(await screen.findByText("The app works. Some parts are limited.")).toBeVisible();
  const parts = screen.getByRole("region", { name: "Parts of the app" });
  const names = within(parts).getAllByRole("heading", { level: 3 });
  expect(names.map((name) => name.textContent)).toEqual(["Background work", "The app"]);
  expect(screen.getByText("Late")).toBeVisible();
});

it("says that the app is down when the status can't be read", async () => {
  show("/status", {
    getStatus: () => Promise.reject(new ApiError("unreachable", "No answer came.")),
  });
  expect(await screen.findByRole("alert")).toHaveTextContent("The app isn’t answering.");
});

it("marks every notice as a draft, also for someone who isn't signed in", async () => {
  for (const { id, title } of LEGAL) {
    expect(isPublicPath(`/legal/${id}`)).toBe(true);
    const { unmount } = show(`/legal/${id}`, {
      getSession: async () => ({ required: true, authenticated: false, role: null, name: null }),
    });
    expect(await screen.findByRole("heading", { name: title, level: 1 })).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent("Draft, needs legal review");
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Status" })).toBeNull();
    unmount();
  }
  expect(isPublicPath("/legalese")).toBe(false);
});

it("finds a topic by its words, and shows the keys", async () => {
  const { user } = show("/help");
  expect(await screen.findByText("Stop paper trading at once")).toBeVisible();
  await user.type(screen.getByLabelText("Search the help"), "recovery codes");
  await user.click(screen.getByRole("link", { name: /^Keep your account safe/ }));
  expect(location.pathname).toBe("/help/your-account");
});

it("doesn't send a viewer to what their role can't do", async () => {
  show("/help/paper-order", signedInAs("viewer"));
  expect(await screen.findByRole("note")).toHaveTextContent("You are signed in as a viewer.");
  expect(screen.queryByRole("button", { name: "Open the order ticket" })).toBeNull();
});

it("shows role-aware onboarding and shadcn Progress on /start", async () => {
  show("/start", {
    ...signedInAs("trader"),
    getGuide: async () => ({
      hidden: false,
      workspace: [],
      you: [
        { key: "watchlist", done: true },
        { key: "order", done: false },
      ],
    }),
  });
  expect(await screen.findByText("Personal activation")).toBeVisible();
  const progress = screen.getByRole("progressbar", { name: "First steps done" });
  expect(progress).toHaveAttribute("aria-valuenow", "50");
  expect(progress).toHaveAttribute("aria-valuetext", "1 of 2 done");
});

it("shows an empty state on /start when there are no steps", async () => {
  show("/start", {
    ...signedInAs("viewer"),
    getGuide: async () => ({ hidden: false, workspace: [], you: [] }),
  });
  expect(await screen.findByText("Nothing to set up")).toBeVisible();
});

it("keeps the menu of help and notice pages", async () => {
  show("/help");
  const menu = await screen.findByRole("navigation", { name: "Help and notices" });
  expect(within(menu).getByRole("link", { name: "Status" })).toBeVisible();
});
