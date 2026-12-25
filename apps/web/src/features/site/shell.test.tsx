import { screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { renderPanel } from "@/test/render";

import { SiteShell } from "./shell";

afterEach(() => history.replaceState(null, "", "/"));

const show = (path = "/pricing", signedOut = false) =>
  renderPanel(<SiteShell path={path}>page</SiteShell>, {
    getSession: async () => ({ required: signedOut, authenticated: false }),
  });

it("lists a title and a line for each page in a header menu, and closes it on a choice", async () => {
  const { user } = show();
  await user.click(screen.getByRole("button", { name: "Product" }));
  const item = await screen.findByRole("menuitem", { name: /^Paper trading/ });
  expect(item).toHaveTextContent("practice money");
  await user.click(item);
  expect(location.pathname).toBe("/features/paper-trading");
  expect(screen.queryByRole("menu")).toBeNull();
});

it("opens a menu and follows a link with the keyboard", async () => {
  const { user } = show();
  screen.getByRole("button", { name: "Solutions" }).focus();
  await user.keyboard("{Enter}");
  expect(await screen.findByRole("menu")).toBeVisible();
  await user.keyboard("{Enter}");
  expect(location.pathname).toBe("/solutions/traders");
});

it("closes the phone menu on a link, also the one to this page", async () => {
  const { user } = show();
  await user.click(screen.getByRole("button", { name: "Open the menu" }));
  const menu = await screen.findByRole("navigation", { name: "All pages" });
  await user.click(within(menu).getByRole("link", { name: "Pricing" }));
  expect(screen.queryByRole("navigation", { name: "All pages" })).toBeNull();
});

it("marks the section in the bottom bar and offers the sign-in", async () => {
  show("/features/research", true);
  const bar = screen.getByRole("navigation", { name: "Quick links" });
  expect(within(bar).getByRole("link", { name: "Features" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  expect(await within(bar).findByRole("link", { name: "Sign in" })).toHaveAttribute(
    "href",
    "/sign-in",
  );
});
