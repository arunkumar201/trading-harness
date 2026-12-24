/** Controls that the code has today. Add one here only when a test in `apps/api` proves it. */
export const CONTROLS: readonly { title: string; items: readonly string[] }[] = [
  {
    title: "Sign-in",
    items: [
      "Passwords are stored as Argon2id hashes. They need 12 characters, and common ones are refused.",
      "Wrong tries are counted, and more tries wait: by default after 5 from one address or 10 for one name in 15 minutes.",
      "Two-step sign-in with an authenticator app and one-time recovery codes. A server can require it for admins or for everyone.",
      "Company sign-in with OpenID Connect.",
    ],
  },
  {
    title: "Sessions",
    items: [
      "The session cookie can’t be read by scripts, is sent only to this site, and needs HTTPS away from your own computer.",
      "The server keeps a keyed hash of each session, not the session itself.",
      "By default a session ends after 60 idle minutes, and after 12 hours at most.",
      "You can see where you are signed in and end a session.",
    ],
  },
  {
    title: "Roles",
    items: [
      "Viewers read. Traders also place paper orders and can stop trading. Admins manage users and risk limits.",
      "Allowing trading again, changing limits and resetting the practice account need an admin who signed in recently.",
    ],
  },
  {
    title: "Separate customers",
    items: [
      "Each query is held to the caller’s organisation, which comes from the sign-in and never from the request.",
      "On PostgreSQL, row security in the database is a second lock on the same rows.",
    ],
  },
  {
    title: "Activity log",
    items: [
      "Each entry carries the hash of the one before it, so a changed or removed entry is found by a check.",
      "The database refuses to update or delete entries. Someone who controls the database itself could still remove that guard.",
    ],
  },
  {
    title: "Money safety",
    items: [
      "No order can reach a broker or an exchange. All trading is with practice money.",
      "Risk limits in code check every paper order, also when it is changed, and one switch stops all trading.",
      "Broker connections can only read, and today only practice brokers inside the app can be connected.",
    ],
  },
  {
    title: "Secrets and data",
    items: [
      "Keys stay on the server and are never part of the web app.",
      "Broker tokens and alert destinations are stored encrypted. Two-step secrets are encrypted when the server is given a key for them.",
      "When an AI model is connected, your questions and the data that answers them go to Google’s Gemini.",
      "You can download what the app holds about you, and close your account.",
    ],
  },
];

export const NOT_CLAIMED = [
  "No certification, such as SOC 2 or ISO 27001.",
  "No security audit or penetration test by a third party.",
  "No promise of uptime, and no support agreement.",
  "No registration with SEBI is stated. The app gives information, not investment advice.",
  "A copy that runs on sample data is for trying the app. How safe a real one is also depends on who runs its server.",
] as const;
