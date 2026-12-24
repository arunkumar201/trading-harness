import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { companyReturn, forgotOrganisation, isForgot, nextPlace } from "@/lib/route";
import { renderPanel } from "@/test/render";

import { CompanyReturn } from "./company-return";
import { ForgotPassword } from "./forgot-password";
import { SignIn } from "./sign-in";

afterEach(() => history.replaceState(null, "", "/"));

const open = (query: string, finishCompanySignIn = vi.fn(async () => undefined)) => {
  history.replaceState(null, "", `/o/beta/company?${query}`);
  const onSignedIn = vi.fn(async () => {});
  const onCode = vi.fn(async () => {});
  renderPanel(<CompanyReturn organisation="beta" onSignedIn={onSignedIn} onCode={onCode} />, {
    finishCompanySignIn,
  });
  return { finishCompanySignIn, onSignedIn, onCode };
};

describe("CompanyReturn", () => {
  it("passes the answer on once and takes it out of the address", async () => {
    const { finishCompanySignIn, onSignedIn } = open("code=c&state=s&iss=https%3A%2F%2Fid.example");
    await vi.waitFor(() => expect(onSignedIn).toHaveBeenCalledOnce());
    expect(finishCompanySignIn).toHaveBeenCalledExactlyOnceWith({
      organisation: "beta",
      code: "c",
      state: "s",
      iss: "https://id.example",
    });
    expect(location.search).toBe("");
  });

  it("shows nothing of what came along with a refusal", async () => {
    const { finishCompanySignIn } = open("error=x&error_description=call+this+number");
    expect(await screen.findByRole("alert")).toHaveTextContent("didn’t let you through");
    expect(screen.queryByText(/call this number/)).toBeNull();
    expect(finishCompanySignIn).not.toHaveBeenCalled();
  });

  it("says why the app refused it", async () => {
    const refuse = vi.fn(async () => {
      throw new ApiError("forbidden", "There is no account for you here.", 403);
    });
    open("code=c&state=s", refuse);
    expect(await screen.findByText("There is no account for you here.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Go to the sign-in" })).toHaveAttribute(
      "href",
      "/o/beta",
    );
  });
});

describe("the sign-in page", () => {
  it("offers only what the server has", async () => {
    renderPanel(<SignIn onSignedIn={vi.fn()} organisation="beta" />, {
      getSignInWays: async () => ({ forgot_password: true, company: "Acme" }),
    });
    expect(await screen.findByRole("button", { name: "Sign in with Acme" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Forgot your password?" })).toHaveAttribute(
      "href",
      "/o/beta/forgot",
    );
  });
});

it("never says whether there is an account", async () => {
  const forgotPassword = vi.fn(async () => {});
  const { user } = renderPanel(<ForgotPassword organisation={null} />, { forgotPassword });
  await user.type(screen.getByLabelText("Name or e-mail address"), "nobody");
  await user.click(screen.getByRole("button", { name: "Send me a link" }));
  expect(await screen.findByText(/If there is an account/)).toBeVisible();
  expect(forgotPassword).toHaveBeenCalledWith("nobody", null);
});

it("knows the addresses of these pages", () => {
  expect(companyReturn("/o/beta/company")).toBe("beta");
  expect(companyReturn("/account/company")).toBeNull();
  expect([isForgot("/forgot"), isForgot("/o/beta/forgot"), isForgot("/x/forgot")]).toEqual([
    true,
    true,
    false,
  ]);
  expect([forgotOrganisation("/forgot"), forgotOrganisation("/o/beta/forgot")]).toEqual([
    null,
    "beta",
  ]);
  expect(nextPlace("?next=/o/beta/company?code=1")).toBe("/");
});
