import type { AuditEntry, AuditKind, AuditUserChange } from "@/api/types";

/** The kinds of entries that a person can pick from. The backend knows which action is of which kind. */
export const GROUPS = {
  all: "All activity",
  orders: "Orders",
  safety: "Stops and limits",
  people: "Sign-ins and users",
  system: "The app itself",
} as const satisfies Record<AuditKind | "all", string>;
export type Group = keyof typeof GROUPS;

const ACTIONS: Record<string, string> = {
  "order.place": "Sent a paper order",
  "order.modify": "Changed a waiting paper order",
  "order.cancel": "Cancelled a paper order",
  "order.report": "Recorded what became of a paper order",
  "order.fill": "Filled a paper order at a sample price",
  "order.settle": "Settled a paper order whose result was not known",
  "draft.create": "Drafted a paper order in the chat",
  "draft.confirm": "Confirmed a drafted paper order",
  "draft.dismiss": "Threw away a drafted paper order",
  "trading.halted": "Stopped trading",
  "trading.reducing": "Allowed only sells",
  "trading.active": "Allowed trading again",
  "trading.reset": "Reset the practice account",
  "limits.change": "Changed the risk limits",
  "limits.company": "Chose who has a practice account, or limited all of them together",
  "limits.load": "Loaded the risk limits",
  "user.add": "Added a user",
  "user.change": "Changed a user",
  "user.remove": "Removed a user",
  "user.operator": "Changed whether a user runs the server",
  "invitation.make": "Made a link to join or for a new password",
  "invitation.use": "Used a link to join or for a new password",
  "invitation.withdraw": "Withdrew a link",
  "organisation.settings": "Set the company’s country, market, currency and time zone",
  "organisation.us_shares": "Switched made-up US shares on or off",
  "company.change": "Changed the company sign-in",
  "company.remove": "Removed the company sign-in",
  "company.connect": "Signed in with the company for the first time",
  "session.company_refused": "Came from the company sign-in and was refused",
  "session.login": "Signed in",
  "session.logout": "Signed out",
  "session.refused": "Tried to sign in and was refused",
  "session.locked": "Tried to sign in too often and has to wait",
  "session.code_refused": "Gave a wrong sign-in code",
  "session.recovery_code": "Signed in with a recovery code",
  "user.sign_out": "Signed a user out everywhere",
  "user.two_step_reset": "Reset a user’s two-step sign-in",
  "account.password": "Changed their own password", // pragma: allowlist secret
  "account.refused": "Gave a wrong password or code of their own",
  "account.sign_out": "Ended sessions of their own",
  "account.two_step_on": "Turned two-step sign-in on",
  "account.two_step_off": "Turned two-step sign-in off",
  "account.recovery_codes": "Made new recovery codes",
  "account.export": "Downloaded their own data",
  "account.close": "Closed their own account",
  "data.export": "Downloaded the data of the workspace",
  "prices.load": "Asked for the prices of past days",
  "prices.load_cancel": "Stopped loading past days",
  "integration.on": "Turned an integration on",
  "integration.off": "Turned an integration off",
  "integration.settings": "Changed the settings of an integration",
  "job.retry": "Ran a job again",
  "job.cancel": "Cancelled a job",
  "account.refresh": "Updated the paper account at new prices",
  "account.recover": "Checked the books after a start",
  "plan.change": "Changed the subscription plan",
  "plan.set": "Set the plan or its limits, as whoever runs the server",
  "alert_target.set": "Set where alerts go",
  "alert_target.confirm": "Confirmed the e-mail address for alerts",
  "alert_target.switch": "Turned a place where alerts go on or off",
  "alert_target.remove": "Removed a place where alerts go",
  "lead_messages.change": "Changed their evening stock leads e-mail",
  "goal.create": "Gave the assistant a goal",
  "goal.change": "Paused a goal or took it up again",
  "goal.delete": "Deleted a goal and its reports",
  "goal.run_now": "Asked for a goal to run now",
  "goal.run": "Ran a goal and saved its report",
  "organisation.add": "Added an organisation",
  "organisation.change": "Changed an organisation",
  "organisation.plan": "Set the plan or its limits of an organisation",
  "organisation.export": "Took a copy of an organisation’s data",
  "organisation.delete": "Deleted an organisation’s data",
  "organisation.restore": "Brought back an organisation’s data",
  "model.added": "Added a forecast model",
  "model.stage": "Changed the stage of a forecast model",
};

/** What was done, as a sentence without its subject. An action that has no words here shows as it is. */
export const actionWords = (action: string): string =>
  Object.hasOwn(ACTIONS, action) ? (ACTIONS[action] ?? action) : action;

const DONE_WORDS: Record<AuditUserChange["done"][number], string> = {
  turned_off: "account turned off",
  turned_on: "account turned on again",
  new_email: "new e-mail address",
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

/**
 * Who did it. The log writes `session:asha:1a2b3c4d`: how they came in, their name and the start of
 * their session. The owner has no name there. `/chat` at the end says that the chat did it for them.
 */
export function actorWords(actor: string): string {
  const inChat = actor.endsWith("/chat");
  const [kind, ...rest] = (inChat ? actor.slice(0, -"/chat".length) : actor).split(":");
  const name = whoIs(kind ?? "", rest);
  if (name === null) return actor;
  if (kind === "goal") return `The assistant, for a goal of ${name}`;
  return inChat ? `${name}, through the chat` : name;
}

function whoIs(kind: string, [first, session]: string[]): string | null {
  switch (kind) {
    case "session":
      return first && session ? first : "Owner";
    case "goal":
      return first ?? "the owner";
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
