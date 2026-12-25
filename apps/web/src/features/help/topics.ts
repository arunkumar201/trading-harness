import type { Role } from "@/api/types";

export interface Topic {
  id: string;
  title: string;
  lead: string;
  /** In order, each a thing to do. */
  steps?: readonly string[];
  good: readonly string[];
  /** Where in the app it is done. */
  open?: { title: string; to: string };
  /** The lowest role that can do it. Left out when everyone can. */
  role?: Exclude<Role, "viewer">;
}

/** Words of buttons and tabs are as on the screen, so that people find them. */
export const TOPICS: readonly Topic[] = [
  {
    id: "find-a-stock",
    title: "Find a stock",
    lead: "Open any NSE or BSE share, and keep the ones you follow in your watchlists.",
    steps: [
      "Press Ctrl K, or ⌘ K on a Mac. On a phone, press the magnifying glass.",
      "Type a symbol or a part of the company’s name, and choose it from the list.",
      "The chart, the order ticket and the AI view all move to that stock.",
      "To follow it, use “Add symbol or company” at the top of the watchlist.",
      "The name beside that box opens another list. “New watchlist” makes one, such as Banks.",
    ],
    good: [
      "Your watchlist is kept with your account, so it is the same on every computer.",
      "The Screener tab filters every stock by price, volume, RSI and more. “Saved screens” keeps filters under a name.",
    ],
    open: { title: "Open the watchlist", to: "/?panel=watchlist" },
  },
  {
    id: "paper-order",
    title: "Place a paper order",
    lead: "Practice money only. No order can reach a broker.",
    steps: [
      "Open the stock, then go to the Trade panel.",
      "Choose Buy or Sell, the order type and the quantity.",
      "Press “Review order”. It shows the value, the costs and what the order does to your limits.",
      "Press the button with the order’s name to send it, or Esc to go back.",
      "Follow it in the Orders tab. A waiting order can be cancelled there, or changed: “Change” gives it another quantity or price in one step.",
    ],
    good: [
      "An order never fills the moment you send it. With sample prices it fills at a later price, in some seconds. With real prices it waits for the next close of a session.",
      "While the market is shut, sample prices go on in a practice session. Orders that fill there say so.",
      "From 15:00 IST on a normal day, an order is for the next session.",
      "An order that breaks a limit is refused, and the reason stands beside it.",
      "Everyone in the workspace shares the one paper account. An admin can start it again with other cash: “Reset” above Holdings.",
    ],
    open: { title: "Open the order ticket", to: "/?panel=trade" },
    role: "trader",
  },
  {
    id: "arrange",
    title: "Arrange the workspace",
    lead: "Move, hide and resize the sections, and keep a layout for each way you work.",
    steps: [
      "Drag a section by the dots in its corner to another place. The menu beside the dots does the same.",
      "Drag the line between two sections to resize them.",
      "Press Customize at the top for ready-made layouts, the tabs under the chart, the density and the theme.",
      "Press Layouts to save the screen as it is now under a name, and to open one that you saved.",
    ],
    good: [
      "How you arranged it is kept with your account, and shows the next time you open the app elsewhere.",
      "The screener and Holdings have a button to choose their columns.",
      "A phone shows one section at a time, so there is nothing to arrange.",
    ],
  },
  {
    id: "forecasts",
    title: "Read a forecast",
    lead: "Estimates of a program, often wrong. They are information, not investment advice.",
    steps: [
      "Open the stock, then the AI view.",
      "Choose how many sessions ahead.",
      "Read the chance of a gain together with how often the model was right before.",
      "Under Rankings, see how the model orders all stocks.",
    ],
    good: [
      "A chance is before costs. The return after costs stands beside it.",
      "With few finished forecasts, the track record says little. The app then says so.",
      "“Sample” means that the forecast comes from made-up prices.",
      "The technical reading looks at past prices only. It is no forecast.",
    ],
    open: { title: "Open the AI view", to: "/?panel=predictions" },
  },
  {
    id: "assistant",
    title: "Ask the assistant",
    lead: "Ask about the market, a stock or your paper account in plain words.",
    steps: [
      "Open the chat, or press Assistant at the top for the whole window.",
      "Type a question, such as “What speaks for and against” and a stock.",
      "Open a step under the answer to see the data it used.",
    ],
    good: [
      "It can prepare a paper order. Only you can send it, with the button on the card, within 5 minutes.",
      "It can’t change limits, users or settings.",
      "Your chats are private to you, for an admin too.",
      "Without an AI model it answers common questions by fixed rules. The status page says which it is.",
    ],
    open: { title: "Open the chat", to: "/?panel=chat" },
    role: "trader",
  },
  {
    id: "goals",
    title: "Set a goal",
    lead: "Let the assistant look at something each day or week and write you a report.",
    steps: [
      "Press Goals at the top, or Ctrl K and then “Open Goals”.",
      "Write what to look at in your own words, and choose the time and the last day.",
      "Press “Save goal”. “Run now” makes a first report at once.",
      "Read each report on the same page.",
    ],
    good: [
      "A goal only reads. It can’t draft or place an order, stop trading or change a limit.",
      "Mention alerts or your watchlist to get suggestions. Each waits on a card until you press it.",
      "Your goals and reports are private to you, for an admin too.",
    ],
    open: { title: "Open Goals", to: "/?view=goals" },
    role: "trader",
  },
  {
    id: "backtest",
    title: "Run a backtest",
    lead: "See how a strategy would have done on past prices.",
    steps: [
      "Open the Backtests tab.",
      "Choose a strategy, the dates and the capital.",
      "Press “Run backtest”. You can go on working while it runs.",
      "Read the return after costs beside the one of holding every stock equally.",
      "Choose two runs to compare them.",
    ],
    good: [
      "Read the warnings on each result first.",
      "A good backtest doesn’t mean that it goes on like that.",
      "Your runs are private to you.",
    ],
    open: { title: "Open backtests", to: "/?panel=backtests" },
    role: "trader",
  },
  {
    id: "alerts",
    title: "Get an alert",
    lead: "Be told when a price or an indicator reaches a level.",
    steps: [
      "Open the stock, then the Alerts tab.",
      "Choose what to watch for and the level.",
      "Add it. Messages show in the same tab.",
    ],
    good: [
      "Alerts are shared: everyone in the workspace sees them.",
      "Messages by Telegram, e-mail or webhook go to one place for the whole workspace, which an admin sets under Account, Where alerts go.",
    ],
    open: { title: "Open alerts", to: "/?panel=alerts" },
    role: "trader",
  },
  {
    id: "stop",
    title: "Stop trading, and risk limits",
    lead: "Stop everything at once, and know what each order is checked against.",
    steps: [
      "Press “Stop trading” at the top, or Ctrl Shift Backspace.",
      "Waiting orders are cancelled and new ones are refused, for everyone.",
      "An admin allows trading again, after a recent sign-in.",
    ],
    good: [
      "The Limits tab shows each limit and how much of it is used.",
      "Only an admin changes the limits, and each change goes to the activity log.",
    ],
    open: { title: "See the limits", to: "/?panel=risk" },
    role: "trader",
  },
  {
    id: "your-account",
    title: "Keep your account safe",
    lead: "Your password, two-step sign-in, open sessions and data.",
    steps: [
      "Open your name at the top, then “Password and sign-in”.",
      "Set up two-step sign-in with an authenticator app, and save the recovery codes.",
      "Under “Where you’re signed in”, end any browser that you don’t know.",
      "Under “Your data”, download what the app holds about you, or close your account.",
    ],
    good: [
      "A session ends after a time without use, and after some hours in any case.",
      "Lost your phone? Use a recovery code, or ask an admin to reset your two-step sign-in.",
    ],
    open: { title: "Open your account", to: "/account" },
  },
  {
    id: "admin",
    title: "Run a workspace",
    lead: "For admins: people, roles, limits and records.",
    steps: [
      "Under Account, Users, add each person and give them the temporary password yourself.",
      "Choose a role: a viewer reads, a trader also trades on paper, an admin manages people and limits.",
      "Set the risk limits in the Admin tab.",
      "Look through the Activity tab now and then. It shows who did what.",
    ],
    good: [
      "Turn an account off when someone leaves. That signs them out everywhere.",
      "Entries of the activity log are tied together, so a check finds one that was changed or removed.",
      "Under Account, Data export, you can take a copy of what the workspace shares.",
    ],
    open: { title: "Open users", to: "/account/users" },
    role: "admin",
  },
];
