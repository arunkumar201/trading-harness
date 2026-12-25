import type { HarnessApi } from "@/api/client";

export type StepName = "remove" | "disable" | "enable" | "signOut" | "resetTwoStep";

interface Step {
  menu: string;
  title: (name: string) => string;
  about: (isSelf: boolean) => string;
  press: string;
  busy: string;
  done: (name: string) => string;
  run: (api: HarnessApi, name: string) => Promise<unknown>;
  /** Takes nothing away. */
  safe?: true;
}

/** What an admin can do to an account, apart from its role and password. */
export const USER_STEPS: Record<StepName, Step> = {
  remove: {
    menu: "Remove",
    title: (name) => `Remove ${name}?`,
    about: (isSelf) =>
      isSelf
        ? "This is you. You will be signed out at once and can't sign in with this name again."
        : "They are signed out at once and can't sign in again. What they did stays in the audit log. To let them back in later, turn the account off instead.",
    press: "Remove user",
    busy: "Removing",
    done: (name) => `${name} was removed and signed out.`,
    run: (api, name) => api.removeUser(name),
  },
  disable: {
    menu: "Turn account off",
    title: (name) => `Turn off the account of ${name}?`,
    about: () =>
      "They are signed out at once and can't sign in until you turn it on again. Their chats, layouts and backtests are kept.",
    press: "Turn off",
    busy: "Turning off",
    done: (name) => `${name} was turned off and signed out.`,
    run: (api, name) => api.changeUser(name, { disabled: true }),
  },
  enable: {
    menu: "Turn account on",
    title: (name) => `Turn on the account of ${name}?`,
    about: () => "They can sign in again with the password they had, and with the same role.",
    press: "Turn on",
    busy: "Turning on",
    done: (name) => `${name} can sign in again.`,
    run: (api, name) => api.changeUser(name, { disabled: false }),
    safe: true,
  },
  signOut: {
    menu: "Sign out everywhere",
    title: (name) => `Sign ${name} out everywhere?`,
    about: (isSelf) =>
      isSelf
        ? "This is you, so it ends this session too."
        : "Every browser they are signed in on asks for the password again. For someone who lost a computer, give them a new password too.",
    press: "Sign out",
    busy: "Signing out",
    done: (name) => `${name} was signed out everywhere.`,
    run: (api, name) => api.signOutUser(name),
  },
  resetTwoStep: {
    menu: "Reset two-step sign-in",
    title: (name) => `Reset two-step sign-in for ${name}?`,
    about: () =>
      "For someone who lost their phone and their recovery codes. Until they set it up again, their password alone signs them in. Their brokers are disconnected. Make sure that it is really them who asks.",
    press: "Reset",
    busy: "Resetting",
    done: (name) => `Two-step sign-in is off for ${name}, and they were signed out.`,
    run: (api, name) => api.resetTwoStep(name),
  },
};
