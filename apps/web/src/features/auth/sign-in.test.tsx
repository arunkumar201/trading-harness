import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi, type SignInAnswer } from "@/api/client";
import { renderPanel } from "@/test/render";

import { SignIn } from "./sign-in";

function setup(
  signIn = vi.fn<(password: string, name?: string) => Promise<SignInAnswer>>().mockResolvedValue(),
) {
  const onSignedIn = vi.fn();
  const view = renderPanel(<SignIn onSignedIn={onSignedIn} />, { signIn });
  return { ...view, signIn, onSignedIn, field: screen.getByLabelText("Password") };
}

describe("SignIn", () => {
  it("sends the password as typed, clears the field and reports back", async () => {
    const { user, field, signIn, onSignedIn } = setup();
    expect(screen.getByLabelText("Name")).toHaveFocus();
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveAttribute("autocomplete", "current-password");
    await user.type(field, " secret {Enter}");
    expect(signIn).toHaveBeenCalledExactlyOnceWith(" secret ");
    expect(onSignedIn).toHaveBeenCalledOnce();
    expect(field).toHaveValue("");
  });

  it("ties the reason for a refusal to the field and lets the person try again", async () => {
    const signIn = vi
      .fn<(password: string) => Promise<void>>()
      .mockRejectedValueOnce(new ApiError("unauthorized", "That password wasn't accepted.", 401))
      .mockResolvedValueOnce();
    const { user, field, onSignedIn } = setup(signIn);
    await user.type(field, "wrong{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent("wasn't accepted");
    expect(field).toHaveAccessibleDescription(/wasn't accepted/);
    expect(field).toBeInvalid();
    expect(field).toHaveValue("");
    expect(field).toHaveFocus();
    expect(onSignedIn).not.toHaveBeenCalled();
    await user.type(field, "right{Enter}");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(onSignedIn).toHaveBeenCalledOnce();
  });

  it("sends a name when there is one", async () => {
    const { user, field, signIn } = setup();
    await user.type(screen.getByLabelText("Name"), " asha ");
    await user.type(field, "secret{Enter}");
    expect(signIn).toHaveBeenCalledExactlyOnceWith("secret", "asha");
  });

  it("asks for a password when the field is empty", async () => {
    const { user, field, signIn } = setup();
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(field).toHaveAccessibleDescription(/Enter your password/);
    expect(signIn).not.toHaveBeenCalled();
  });

  it("says that the wait is on, away from the password field", async () => {
    const wait = new ApiError("too_many_requests", "Too many login tries. Wait 15 minutes.", 429);
    const { user, field } = setup(vi.fn(() => Promise.reject(wait)));
    await user.type(field, "secret{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Wait 15 minutes");
    expect(field).toBeValid();
  });

  it("shows what was typed only when asked, and warns about Caps Lock", async () => {
    const { user, field } = setup();
    await user.click(screen.getByRole("button", { name: "Show characters" }));
    expect(field).toHaveAttribute("type", "text");
    await user.click(screen.getByRole("button", { name: "Hide characters" }));
    expect(field).toHaveAttribute("type", "password");
    await user.click(field);
    await user.keyboard("{CapsLock}a");
    expect(screen.getByText("Caps Lock is on.")).toBeVisible();
    await user.keyboard("{CapsLock}b");
    expect(screen.queryByText("Caps Lock is on.")).toBeNull();
  });

  it("asks for the code of someone with two-step sign-in", async () => {
    const signIn = vi.fn<HarnessApi["signIn"]>().mockResolvedValue("code");
    const signInWithCode = vi
      .fn<HarnessApi["signInWithCode"]>()
      .mockRejectedValueOnce(new ApiError("wrong_code", "That code isn't right.", 401))
      .mockResolvedValue();
    const onSignedIn = vi.fn();
    const { user } = renderPanel(<SignIn onSignedIn={onSignedIn} />, { signIn, signInWithCode });
    await user.type(screen.getByLabelText("Name"), "asha");
    await user.type(screen.getByLabelText("Password"), "secret{Enter}");
    const code = await screen.findByLabelText("Code from the app");
    expect(code).toHaveFocus();
    expect(onSignedIn).not.toHaveBeenCalled();
    await user.type(code, "123456"); // six digits are enough, with no press
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't right");
    await user.click(screen.getByRole("button", { name: /Use a recovery code/ }));
    await user.type(screen.getByLabelText("Recovery code"), "abcd{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("all 16 characters");
    await user.clear(screen.getByLabelText("Recovery code"));
    await user.type(screen.getByLabelText("Recovery code"), "abcd-efgh-ijkl-mnop{Enter}");
    expect(signInWithCode).toHaveBeenLastCalledWith("abcd-efgh-ijkl-mnop");
    await vi.waitFor(() => expect(onSignedIn).toHaveBeenCalledOnce());
  });

  it("goes back to the password when the time for the code is over", async () => {
    const late = new ApiError("unauthorized", "Enter your password again.", 401);
    const { user } = renderPanel(<SignIn onSignedIn={vi.fn()} startAtCode />, {
      signInWithCode: () => Promise.reject(late),
    });
    await user.type(screen.getByLabelText("Code from the app"), "123456");
    expect(await screen.findByLabelText("Password")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Enter your password again.");
  });

  it("shows that it is busy and sends only once", async () => {
    const answers = new EventTarget();
    const signIn = vi.fn(
      () => new Promise<void>((resolve) => answers.addEventListener("arrived", () => resolve())),
    );
    const { user, field, onSignedIn } = setup(signIn);
    await user.type(field, "secret{Enter}");
    expect(screen.getByRole("button", { name: "Signing in" })).toBeDisabled();
    await user.type(field, "x{Enter}");
    expect(signIn).toHaveBeenCalledOnce();
    answers.dispatchEvent(new Event("arrived"));
    await vi.waitFor(() => expect(onSignedIn).toHaveBeenCalledOnce());
  });
});
