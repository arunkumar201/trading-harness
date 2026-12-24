import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { AuthFrame } from "./auth-frame";
import { FirstAdmin, NotSetUp } from "./gates";
import { SignIn } from "./sign-in";
import { TwoStepSetupFlow } from "./two-step-setup";

afterEach(() => {
  localStorage.clear();
  usePreferences.setState({ theme: "dark" });
});

describe("FirstAdmin", () => {
  it("validates fields, updates strength guidance, and creates the first admin", async () => {
    const addUser = vi.fn(async () => ({
      name: "asha.rao",
      role: "admin" as const,
      created_at: "2026-12-24",
    }));
    const signIn = vi.fn(async () => undefined);
    const onSignedIn = vi.fn(async () => {});
    const onSkip = vi.fn();

    const { user } = renderPanel(<FirstAdmin onSignedIn={onSignedIn} onSkip={onSkip} />, {
      getSession: async () => ({ required: false, authenticated: false, setup: "open" }),
      addUser,
      signIn,
    });

    expect(screen.getByRole("heading", { name: "Make the first admin account" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Make the account" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/short name without spaces/);

    await user.type(screen.getByLabelText("Name"), "Asha.Rao");
    await user.type(screen.getByLabelText("Password"), "short");
    expect(screen.getByText("Needs 12+ characters")).toBeVisible();

    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), "four quiet green lamps");
    expect(screen.getByText("Strong passphrase")).toBeVisible();

    await user.type(screen.getByLabelText("Password again"), "four quiet green lamps");
    await user.click(screen.getByRole("button", { name: "Make the account" }));

    expect(addUser).toHaveBeenCalledWith({
      name: "asha.rao",
      role: "admin",
      password: "four quiet green lamps",
      temporary: false,
    });
    expect(signIn).toHaveBeenCalledWith("four quiet green lamps", "asha.rao");
    expect(onSignedIn).toHaveBeenCalledOnce();

    await user.click(screen.getByRole("button", { name: "Continue without an account" }));
    expect(onSkip).toHaveBeenCalledOnce();
  });
});

describe("NotSetUp", () => {
  it("explains local setup without leaking env vars and retries on click", async () => {
    const onRetry = vi.fn();
    const { container, user } = renderPanel(<NotSetUp onRetry={onRetry} />);

    expect(screen.getByRole("heading", { name: /isn’t set up yet/ })).toBeVisible();
    expect(container.textContent).not.toMatch(/HARNESS_|python/);

    await user.click(screen.getByRole("button", { name: "Look again" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});

describe("TwoStepSetupFlow", () => {
  it("guides from QR scan to 10 recovery codes", async () => {
    const beginTwoStep = vi.fn(async () => ({
      secret: "JBSWY3DPEHPK3PXP",
      uri: "otpauth://totp/TradingHarness:asha?secret=JBSWY3DPEHPK3PXP",
    }));
    const codes = Array.from({ length: 10 }, (_, idx) => `ABCD-EFGH-IJKL-000${idx}`);
    const confirmTwoStep = vi.fn(async () => codes);
    const onTurnedOn = vi.fn();
    const onDone = vi.fn(async () => {});

    const { user } = renderPanel(<TwoStepSetupFlow onTurnedOn={onTurnedOn} onDone={onDone} />, {
      beginTwoStep,
      confirmTwoStep,
    });

    await user.click(screen.getByRole("button", { name: "Set up two-step sign-in" }));
    expect(await screen.findByRole("img", { name: /QR code/ })).toBeVisible();
    expect(screen.getByText("JBSW Y3DP EHPK 3PXP")).toBeVisible();

    await user.type(screen.getByLabelText("Code from the app"), "123456");
    expect(confirmTwoStep).toHaveBeenCalledWith("123456");
    expect(onTurnedOn).toHaveBeenCalledOnce();

    const region = await screen.findByRole("region", { name: "Recovery codes" });
    expect(region).toBeVisible();
    expect(screen.getAllByRole("listitem")).toHaveLength(10);

    await user.click(screen.getByRole("button", { name: "I saved them" }));
    expect(onDone).toHaveBeenCalledOnce();
  });
});

describe("AuthFrame & SignIn disclosure", () => {
  it("toggles theme and expands Can't sign in help", async () => {
    usePreferences.setState({ theme: "light" });
    const { user } = renderPanel(
      <AuthFrame title="Test frame">
        <p>Body</p>
      </AuthFrame>,
    );

    await user.click(screen.getByRole("button", { name: "Use the dark theme" }));
    expect(usePreferences.getState().theme).toBe("dark");

    const { user: user2 } = renderPanel(<SignIn onSignedIn={vi.fn()} />);
    const trigger = screen.getByRole("button", { name: "Can’t sign in?" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await user2.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/An admin of your workspace/)).toBeVisible();
  });
});
