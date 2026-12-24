import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { renderPanel } from "@/test/render";

import { Join } from "./join";

afterEach(() => history.replaceState(null, "", "/"));

const PASSWORD = "four words of mine";
const NEW_ADMIN = {
  organisation: { slug: "beta", name: "Beta Capital" },
  role: "admin" as const,
  user: null,
};

function open(methods: Partial<HarnessApi>) {
  history.replaceState(null, "", "/join#the-secret");
  const onSignedIn = vi.fn(async () => {});
  const { user } = renderPanel(<Join onSignedIn={onSignedIn} />, methods);
  return { user, onSignedIn };
}

it("makes the account and signs in at the organisation of the link", async () => {
  const lookAtLink = vi.fn(async () => NEW_ADMIN);
  const acceptLink = vi.fn(async () => NEW_ADMIN);
  const signIn = vi.fn(async () => undefined);
  const { user, onSignedIn } = open({ lookAtLink, acceptLink, signIn });
  expect(await screen.findByRole("heading", { name: "Join Beta Capital" })).toBeVisible();
  // The secret doesn't stay in the address.
  expect(location.href).not.toContain("the-secret");
  expect(lookAtLink).toHaveBeenCalledWith("the-secret");
  await user.type(screen.getByLabelText("Name"), "Mira");
  await user.type(screen.getByLabelText("Password"), PASSWORD);
  await user.type(screen.getByLabelText("Password again"), PASSWORD);
  await user.click(screen.getByRole("button", { name: "Join" }));
  expect(acceptLink).toHaveBeenCalledWith({
    secret: "the-secret",
    name: "mira",
    password: PASSWORD,
  });
  expect(signIn).toHaveBeenCalledWith(PASSWORD, "mira", "beta");
  expect(onSignedIn).toHaveBeenCalledOnce();
});

it("asks for no name when the link is for a new password", async () => {
  open({ lookAtLink: async () => ({ ...NEW_ADMIN, role: null, user: "asha" }) });
  expect(await screen.findByRole("heading", { name: "Choose a new password" })).toBeVisible();
  expect(screen.queryByLabelText("Name")).toBeNull();
});

it("says why a link doesn’t work", async () => {
  open({
    lookAtLink: async () => {
      throw new ApiError("not_found", "This link doesn't work. Ask for a new one.", 404);
    },
  });
  expect(await screen.findByText(/Ask for a new one/)).toBeVisible();
});
