const WORDS: Record<string, string> = {
  "order.place": "Order sent",
  "order.cancel": "Order cancelled",
  "draft.create": "Order drafted in the chat",
  "draft.confirm": "Drafted order confirmed",
  "draft.dismiss": "Drafted order dismissed",
  "trading.halted": "Trading stopped",
  "trading.reducing": "Only sells allowed",
  "trading.active": "Trading allowed again",
  "account.refresh": "Account updated at new prices",
  "account.recover": "Books checked after a start",
  "limits.change": "Limits changed",
  "user.add": "User added",
  "user.change": "User changed",
  "user.remove": "User removed",
  "session.login": "Signed in",
  "session.logout": "Signed out",
  "session.refused": "Sign-in refused",
  "session.code_refused": "Sign-in code refused",
  "session.recovery_code": "Recovery code used",
  "session.locked": "Sign-in locked after too many tries",
  "user.sign_out": "User signed out everywhere",
  "user.two_step_reset": "User’s two-step sign-in reset",
  "account.password": "Own password changed", // pragma: allowlist secret
  "account.refused": "Own password or code refused",
  "account.sign_out": "Own sessions ended",
  "account.two_step_on": "Two-step sign-in turned on",
  "account.two_step_off": "Two-step sign-in turned off",
  "account.recovery_codes": "New recovery codes made",
};

/** An action that this version has no words for shows as the log has it. */
export const actionWords = (action: string): string => WORDS[action] ?? action;
