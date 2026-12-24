import type { AuditEntry, AuditUserChange } from "@/api/types";

/** The kinds of entries that a person can pick from. */
export const GROUPS = {
  all: "All activity",
  orders: "Orders",
  safety: "Stops and limits",
  people: "Sign-ins and users",
  system: "The app itself",
} as const;
export type Group = keyof typeof GROUPS;

const ACTIONS: Record<string, { words: string; group: Exclude<Group, "all"> }> = {
  "order.place": { words: "Sent a paper order", group: "orders" },
  "order.cancel": { words: "Cancelled a paper order", group: "orders" },
  "order.report": { words: "Recorded what became of a paper order", group: "orders" },
  "order.settle": { words: "Settled a paper order whose result was not known", group: "orders" },
  "draft.create": { words: "Drafted a paper order in the chat", group: "orders" },
  "draft.confirm": { words: "Confirmed a drafted paper order", group: "orders" },
  "draft.dismiss": { words: "Threw away a drafted paper order", group: "orders" },
  "trading.halted": { words: "Stopped trading", group: "safety" },
  "trading.reducing": { words: "Allowed only sells", group: "safety" },
  "trading.active": { words: "Allowed trading again", group: "safety" },
  "limits.change": { words: "Changed the risk limits", group: "safety" },
  "limits.load": { words: "Loaded the risk limits", group: "safety" },
  "user.add": { words: "Added a user", group: "people" },
  "user.change": { words: "Changed a user", group: "people" },
  "user.remove": { words: "Removed a user", group: "people" },
  "session.login": { words: "Signed in", group: "people" },
  "session.logout": { words: "Signed out", group: "people" },
  "session.refused": { words: "Tried to sign in and was refused", group: "people" },
  "session.locked": { words: "Tried to sign in too often and has to wait", group: "people" },
  "session.code_refused": { words: "Gave a wrong sign-in code", group: "people" },
  "session.recovery_code": { words: "Signed in with a recovery code", group: "people" },
  "user.sign_out": { words: "Signed a user out everywhere", group: "people" },
  "user.two_step_reset": { words: "Reset a user’s two-step sign-in", group: "people" },
  "account.password": { words: "Changed their own password", group: "people" }, // pragma: allowlist secret
  "account.refused": { words: "Gave a wrong password or code of their own", group: "people" },
  "account.sign_out": { words: "Ended sessions of their own", group: "people" },
  "account.two_step_on": { words: "Turned two-step sign-in on", group: "people" },
  "account.two_step_off": { words: "Turned two-step sign-in off", group: "people" },
  "account.recovery_codes": { words: "Made new recovery codes", group: "people" },
  "prices.load": { words: "Asked for the prices of past days", group: "system" },
  "prices.load_cancel": { words: "Stopped loading past days", group: "system" },
  "integration.on": { words: "Turned an integration on", group: "system" },
  "integration.off": { words: "Turned an integration off", group: "system" },
  "integration.settings": { words: "Changed the settings of an integration", group: "system" },
  "job.retry": { words: "Ran a job again", group: "system" },
  "job.cancel": { words: "Cancelled a job", group: "system" },
  "account.refresh": { words: "Updated the paper account at new prices", group: "system" },
  "account.recover": { words: "Checked the books after a start", group: "system" },
  "model.added": { words: "Added a forecast model", group: "system" },
  "model.stage": { words: "Changed the stage of a forecast model", group: "system" },
};

/** What was done, as a sentence without its subject. An action that has no words here shows as it is. */
export const actionWords = (action: string): string =>
  Object.hasOwn(ACTIONS, action) ? (ACTIONS[action]?.words ?? action) : action;

const DONE_WORDS: Record<AuditUserChange["done"][number], string> = {
  turned_off: "account turned off",
  turned_on: "account turned on again",
  new_password: "new password", // pragma: allowlist secret
  temporary_password: "temporary password", // pragma: allowlist secret
};

/** Whom it is about and what changed: "ravi: role from viewer to trader". Null when `Who` says it. */
export function userWords({ actor, user, user_change: change }: AuditEntry): string | null {
  if (!user || actor.split(":")[1]?.replace("/chat", "") === user) return null;
  if (!change) return user;
  const { role_before: before, role_after: after } = change;
  const role = before && after ? `role from ${before} to ${after}` : (before ?? after);
  const what = [role, ...change.done.map((done) => DONE_WORDS[done])].filter(Boolean);
  return what.length ? `${user}: ${what.join(", ")}` : user;
}

/** An action that this version doesn't know belongs to no group, so only "All activity" has it. */
export const isInGroup = (action: string, group: Group): boolean =>
  group === "all" || (Object.hasOwn(ACTIONS, action) && ACTIONS[action]?.group === group);

/**
 * Who did it. The log writes `session:asha:1a2b3c4d`: how they came in, their name and the start of
 * their session. The owner has no name there. `/chat` at the end says that the chat did it for them.
 */
export function actorWords(actor: string): string {
  const inChat = actor.endsWith("/chat");
  const [kind, ...rest] = (inChat ? actor.slice(0, -"/chat".length) : actor).split(":");
  const name = whoIs(kind ?? "", rest);
  if (name === null) return actor;
  return inChat ? `${name}, through the chat` : name;
}

function whoIs(kind: string, [first, session]: string[]): string | null {
  switch (kind) {
    case "session":
      return first && session ? first : "Owner";
    case "local":
      return "This computer, without a sign-in";
    case "token":
      return "A script";
    case "system":
      return "The app";
    case "anonymous":
      return first ? `Someone who gave the name ${first}` : "Someone not signed in";
    default:
      return null;
  }
}
