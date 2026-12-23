import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { renderPanel } from "@/test/render";

import { SignIn } from "./sign-in";

function setup(
  signIn = vi.fn<(password: string, name?: string) => Promise<void>>().mockResolvedValue(),
) {
  const onSignedIn = vi.fn();
  const view = renderPanel(<SignIn onSignedIn={onSignedIn} />, { signIn });
  return { ...view, signIn, onSignedIn, field: screen.getByLabelText("Password") };
}

describe("SignIn", () => {
  it("sends the password as typed, clears the field and reports back", async () => {
    const { user, field, signIn, onSignedIn } = setup();
    expect(field).toHaveFocus();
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

  it("hands over who has signed in", async () => {
    const session = { required: true, authenticated: true, role: "viewer", name: "asha" } as const;
    const onSignedIn = vi.fn();
    const { user } = renderPanel(<SignIn onSignedIn={onSignedIn} />, {
      signIn: async () => {},
      getSession: async () => session,
    });
    await user.type(screen.getByLabelText("Password"), "secret{Enter}");
    expect(onSignedIn).toHaveBeenCalledExactlyOnceWith(session);
  });

  it("says so when the browser threw the cookie away, as on a plain http address", async () => {
    const onSignedIn = vi.fn();
    const { user } = renderPanel(<SignIn onSignedIn={onSignedIn} />, {
      signIn: async () => {},
      getSession: async () => ({ required: true, authenticated: false, role: null, name: null }),
    });
    await user.type(screen.getByLabelText("Password"), "secret{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/password is right.*over https/);
    expect(onSignedIn).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("asks for a password when the field is empty", async () => {
    const { user, field, signIn } = setup();
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(field).toHaveAccessibleDescription(/Enter your password/);
    expect(signIn).not.toHaveBeenCalled();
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
