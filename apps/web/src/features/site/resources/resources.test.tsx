import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Session } from "@/api/types";
import { renderPanel } from "@/test/render";

import {
  ChangelogPage,
  DocsPage,
  LegalSitePage,
  NotFoundPage,
  PublicStatusPage,
  SignUpPage,
} from ".";

const OUTSIDE: Session = { required: true, authenticated: false };
const outside = { getSession: async () => OUTSIDE };

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

it("says how to run the app and links each feature", () => {
  renderPanel(<DocsPage />, outside);
  expect(screen.getByRole("heading", { level: 1, name: "Get started" })).toBeVisible();
  expect(screen.getByText(/scripts\/dev\.sh/)).toBeVisible();
  expect(screen.getByRole("link", { name: "Paper trading" })).toHaveAttribute(
    "href",
    "/features/paper-trading",
  );
});

it("lists the changes by day, newest first", () => {
  renderPanel(<ChangelogPage />, outside);
  const days = [...document.querySelectorAll("time")].map((time) => time.dateTime);
  expect(days.length).toBeGreaterThan(1);
  expect(days).toEqual(days.toSorted().toReversed());
});

it("says whether the server answers, and checks again", async () => {
  vi.stubEnv("VITE_DATA_SOURCE", "api");
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response('{"status":"ok"}'))
    // What a web server without the API behind it sends: the app's own page.
    .mockResolvedValueOnce(new Response("<!doctype html>"));
  vi.stubGlobal("fetch", fetch);
  const { user } = renderPanel(<PublicStatusPage />, outside);
  expect(await screen.findByText("The server answers")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Check again" }));
  expect(await screen.findByText("The server doesn’t answer")).toBeVisible();
  expect(fetch).toHaveBeenCalledWith("/healthz", expect.anything());
});

it("asks no server when the data is a sample", () => {
  vi.stubEnv("VITE_DATA_SOURCE", "sample");
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  renderPanel(<PublicStatusPage />, outside);
  expect(screen.getByText("There is no server to check")).toBeVisible();
  expect(fetch).not.toHaveBeenCalled();
});

it("says that there is no open sign-up, and offers the ways in", async () => {
  renderPanel(<SignUpPage />, outside);
  expect(screen.getByText(/Open sign-up is not available yet/)).toBeVisible();
  expect(screen.getByRole("link", { name: "Join with invitation" })).toHaveAttribute(
    "href",
    "/join",
  );
  expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/sign-in");
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("leads to the first admin while there is none", async () => {
  renderPanel(<SignUpPage />, {
    getSession: async () => ({ ...OUTSIDE, setup: "open" as const }),
  });
  expect(await screen.findByRole("link", { name: "Create the first admin" })).toHaveAttribute(
    "href",
    "/setup",
  );
});

it("offers a way on from an address that has no page", () => {
  renderPanel(<NotFoundPage />, outside);
  expect(screen.getByRole("link", { name: "Go to the home page" })).toHaveAttribute(
    "href",
    "/welcome",
  );
});

it("shows the cookie notice as a draft, and no page for an unknown notice", () => {
  const { unmount } = renderPanel(<LegalSitePage id="cookies" />, outside);
  expect(screen.getByRole("heading", { level: 1, name: "Cookies" })).toBeVisible();
  expect(screen.getByRole("note")).toHaveTextContent("Draft, needs legal review");
  expect(screen.getByText(/harness_session/)).toBeVisible();
  unmount();
  renderPanel(<LegalSitePage id="nothing" />, outside);
  expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
});
