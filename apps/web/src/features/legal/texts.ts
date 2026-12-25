/**
 * Drafts for a lawyer to work from. They describe what the app does and promise nothing. What only the
 * company or its lawyer can say stands in [square brackets]: never fill one in with a guess.
 */
export interface Notice {
  id: "risk" | "terms" | "privacy" | "cookies";
  title: string;
  lead: string;
  sections: readonly { title: string; text?: readonly string[]; items?: readonly string[] }[];
}

export const LEGAL: readonly Notice[] = [
  {
    id: "risk",
    title: "Risk notice",
    lead: "What the forecasts, scores and paper results here can’t tell you.",
    sections: [
      {
        title: "This is not investment advice",
        text: [
          "The app shows information: prices, news, estimates and tests on past prices. It doesn’t know your money, your aims or how much you can afford to lose, and it doesn’t tell you to buy or sell anything.",
          "[Whether the company needs a registration with SEBI to offer this, and its number if it has one. For the lawyer.]",
        ],
      },
      {
        title: "Forecasts are often wrong",
        items: [
          "A forecast is an estimate that a program made from past prices. Past prices don’t decide future ones.",
          "A chance of 60% also means that it goes the other way 4 times in 10, even if the model is right about the chance.",
          "The app shows how often each model was right. With few finished forecasts, that share says little.",
          "The technical score, the news links and the assistant’s answers can be wrong too. Check them before you rely on them.",
        ],
      },
      {
        title: "Paper trading is not real trading",
        items: [
          "All money here is practice money. No order reaches a broker or an exchange.",
          "Orders fill at the close of a session, or at a made-up sample price, at one price and in full or in part by fixed rules. A real order can fill at a worse price, or not at all.",
          "Costs are worked out from published charges and may differ from what a broker takes.",
          "A good paper result or backtest doesn’t mean that the same trades would have made money.",
        ],
      },
      {
        title: "Data can be late, wrong or made up",
        items: [
          "Where the app shows “Sample”, the prices, news or forecasts are made up. They say nothing about a real stock.",
          "Real data can be late or have errors. The status page says how old each kind is.",
        ],
      },
      {
        title: "If you trade with real money elsewhere",
        text: [
          "You can lose money, also all of it. Decide for yourself, and ask an adviser who is registered for it if you are not sure.",
        ],
      },
    ],
  },
  {
    id: "terms",
    title: "Terms of use",
    lead: "What the app is for, and what is expected of the people who use it.",
    sections: [
      {
        title: "Who offers this app",
        text: ["[Name, address and registration of the company, and how to reach it.]"],
      },
      {
        title: "What the app does",
        text: [
          "It is a workspace for research and paper trading in shares listed on NSE and BSE. It has charts, news, forecasts, backtests, alerts, an assistant and a practice account. It can’t place a real order.",
        ],
      },
      {
        title: "Your account",
        items: [
          "Accounts are given out by an admin of your workspace, who also decides what your role may do.",
          "Keep your password and recovery codes to yourself. What is done with your sign-in is recorded under your name.",
          "Tell an admin at once if you think that someone else can get in.",
          "You can close your account yourself under Account, Your data, unless you are the last admin.",
        ],
      },
      {
        title: "Fair use",
        items: [
          "Don’t try to get around the sign-in, the roles or the risk limits.",
          "Don’t pass on market data unless its source allows it. [Terms of the data suppliers.]",
          "Don’t enter what you have no right to share, such as information about a company that isn’t public.",
        ],
      },
      {
        title: "Not advice",
        text: ["Nothing in the app is investment advice. The risk notice says more about this."],
      },
      {
        title: "Still to be written",
        text: ["The app makes no statement on these yet:"],
        items: [
          "[Price, billing, renewal and refunds]",
          "[Availability and support]",
          "[Liability and warranty]",
          "[Rights in the app and in what people make with it]",
          "[Ending the contract, and changes to these terms]",
          "[Law and courts that apply, and complaints]",
        ],
      },
    ],
  },
  {
    id: "privacy",
    title: "Privacy",
    lead: "What the app keeps about you, who can see it, and how to get or delete it.",
    sections: [
      {
        title: "Who is responsible",
        text: [
          "[Name and address of the company, and the person to write to about personal data. Also who is responsible when your employer runs the workspace.]",
        ],
      },
      {
        title: "What the app keeps",
        items: [
          "Your name in the app, your role, and when your account was made and last used. Your e-mail address, where an admin or your company’s sign-in gave one. The app doesn’t ask for a phone number.",
          "Your password as a one-way hash, which can’t be turned back into the password. With two-step sign-in, its secret as well, and hashes of your recovery codes.",
          "Where you are signed in: the time, the network address and the kind of browser. Also failed tries to sign in.",
          "What you make: chats, backtests, research, order drafts, your watchlist and saved layouts.",
          "The activity log: who signed in, placed an order or changed a setting, and when.",
        ],
      },
      {
        title: "Who can see it",
        items: [
          "Your chats, backtests, research and drafts: in the app, only you. An admin can’t open them there.",
          "The paper account, its orders, the alerts and the activity log: everyone in the workspace.",
          "Accounts and roles: admins.",
          "Whoever runs the server can reach its database, and with it everything that is stored.",
        ],
      },
      {
        title: "What leaves the server",
        items: [
          "Where an AI model is connected, your questions to the assistant and the data that answers them go to Google’s Gemini. The status page says whether one is. [Contract with the supplier, and the country.]",
          "Alerts go out by Telegram, e-mail or a webhook where an admin of your workspace, or whoever runs the server, set that up.",
          "Where the server can send e-mail, links to join, links for a new password and notices of a new sign-in go to your address, and so does the evening list of leads if you turn it on. With company sign-in, your browser goes to your company’s own sign-in service.",
          "The app has no advertising and no tracking by others.",
        ],
      },
      {
        title: "Cookies and your browser",
        text: [
          "One cookie keeps you signed in. Two others last a few minutes: one between your password and your code, one while you sign in with your company’s service. The browser also remembers your watchlist, theme and the arrangement of the screen. All of it is needed for the app to work as it does.",
        ],
      },
      {
        title: "Get a copy, or delete it",
        items: [
          "Account, Your data gives you a file with what the app holds about you.",
          "On the same page you can close your account. Your sign-in, chats, backtests, research, drafts, watchlist and layouts are then deleted at once.",
          "If an admin removes your account instead, your sign-in, watchlist and layouts are deleted. Your chats, backtests, research and drafts stay in the database, where nobody can open them in the app.",
          "The activity log keeps its entries with your name. Each entry is tied to the one before it, so that a check finds one that was changed or removed. The app itself removes none. [Legal ground for keeping it, and for how long.]",
          "Copies in backups stay until whoever runs the server deletes those. [How long backups are kept.]",
        ],
      },
      {
        title: "How long things are kept",
        text: [
          "A session ends by itself after some hours. Chats, backtests, research and the activity log have no end date now. [Periods to be decided.]",
        ],
      },
      {
        title: "Your rights",
        text: ["[Rights under the law that applies, and where to complain.]"],
      },
    ],
  },
  {
    id: "cookies",
    title: "Cookies",
    lead: "What the app stores in your browser, what for, and how to remove it.",
    sections: [
      {
        title: "Cookies the app sets",
        text: [
          "All are needed to sign in. Scripts on the page can’t read them, the browser sends them to this site only, and away from the server’s own computer they are sent over HTTPS only.",
        ],
        items: [
          "harness_session keeps you signed in, for up to 12 hours unless whoever runs the server chose another time. The sign-in also ends after a while without use, 60 minutes unless changed.",
          "harness_login_step lasts up to 5 minutes, between your password and your two-step code.",
          "harness_company_step lasts up to 10 minutes, while you sign in with your company’s service.",
        ],
      },
      {
        title: "Kept in your browser until removed",
        text: [
          "This is local storage, which is not sent to the server with each request. The name of some entries ends with your organisation and sign-in name.",
        ],
        items: [
          "Settings such as theme, watchlists, saved screens and the arrangement of the screen.",
          "Chart settings and drawings, alerts kept in this browser and news filters.",
          "The sizes of panels, whether the sidebar and the chat list are open, and whether the voice typing note was shown.",
          "The organisation you last signed in to, and whether you put off making the first admin.",
          "On a copy that runs on sample data, the practice account and what you make in it.",
        ],
      },
      {
        title: "Kept until the tab closes",
        items: [
          "The last open chat, text you have not sent, and your answers to what the assistant proposed.",
          "Paper orders that were sent and have had no answer yet.",
          "The page to return to after a company sign-in.",
        ],
      },
      {
        title: "Nothing for advertising or tracking",
        text: [
          "The app’s pages set no advertising or analytics cookies and load none from others. Your company’s sign-in service, if you use it, sets its own on its site.",
          "[Whether hosting or another service in front of the server sets cookies of its own. For whoever runs it.]",
          "[Whether the law that applies asks for consent to any of this. For the lawyer.]",
        ],
      },
      {
        title: "Remove it",
        text: [
          "Signing out ends the session. It leaves your settings in the browser. Closing your account removes the entries kept under your name in that browser. Clearing this site’s data in your browser removes all of it.",
        ],
      },
    ],
  },
];
