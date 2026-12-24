export interface SolutionContent {
  headline: string;
  lead: string;
  /** What gets in the way, what the app does about it, and the feature that does it. */
  answers: readonly (readonly [problem: string, answer: string, feature: string])[];
  /** A first use, in order. */
  steps: readonly (readonly [title: string, text: string])[];
  limits: readonly string[];
  features: readonly string[];
}

/** Every "answer", "step" and "limit" says only what the code does today. */
export const SOLUTION_CONTENT: Record<string, SolutionContent> = {
  traders: {
    headline: "Practise an idea before money is at risk",
    lead: "Test a rule on past prices, then follow it with practice money and limits you set.",
    answers: [
      [
        "An idea that feels right is hard to judge without a record.",
        "Run it as a backtest on past prices and read the result beside a benchmark.",
        "backtests",
      ],
      [
        "Charges and taxes are easy to leave out of the sums.",
        "A backtest takes off brokerage and taxes, and an order shows its costs before you send it.",
        "paper-trading",
      ],
      [
        "Choosing which shares to look at takes time.",
        "After each session a short list of leads gives the reasons for and against each one.",
        "daily-leads",
      ],
      [
        "In a fast market it is easy to buy more than you meant to.",
        "An order over one of your risk limits is refused, with the reason.",
        "risk-limits",
      ],
    ],
    steps: [
      ["Pick shares to follow", "Make a watchlist and open a chart."],
      ["Test the idea", "Choose a built-in rule and the dates, then run the backtest."],
      ["Place a practice order", "Review the value, the costs and the limits, then confirm."],
      ["Look back", "Follow the order, the position and how the paper account did."],
    ],
    limits: [
      "No order reaches a broker or an exchange.",
      "Prices are made up until a real source is connected.",
      "A good backtest or paper result doesn't mean later trades would make money.",
    ],
    features: ["backtests", "paper-trading", "risk-limits", "daily-leads", "alerts"],
  },
  research: {
    headline: "Reports you can check line by line",
    lead: "Read sourced claims about a share. With a Gemini key, see what speaks for it and against it.",
    answers: [
      [
        "A summary without sources can't be checked.",
        "Each claim in a report cites where it came from. With a Gemini key, a reviewer checks the claims.",
        "research",
      ],
      [
        "One view of a share misses the case against it.",
        "Seven researchers cover price, market, company, news, risk, a strategy test and forecasts. With a Gemini key, a bull and a bear argue.",
        "research",
      ],
      [
        "News about a sector is easy to miss when you follow single shares.",
        "Headlines and announcements are linked to the shares they may bear on, with the reason.",
        "news",
      ],
    ],
    steps: [
      ["Choose a share", "Read its timeline, then ask for a report on it."],
      ["Read the claims", "Open the source of any claim you want to check."],
      ["Check the numbers", "Compare with the forecast track record and the technical view."],
      ["Keep the run", "Past runs stay private to you."],
    ],
    limits: [
      "A report never says buy or sell.",
      "Without an AI model key, the run collects facts but writes less analysis.",
      "With sample data, a report is about made-up figures.",
    ],
    features: ["research", "news", "stock-timeline", "forecasts", "assistant"],
  },
  teams: {
    headline: "One paper account that a team can trust",
    lead: "Everyone sees the same orders and alerts, and each person has a role.",
    answers: [
      [
        "Notes in separate spreadsheets drift apart.",
        "The workspace shares one paper account, with its orders, positions and alerts.",
        "paper-trading",
      ],
      [
        "Without roles, anyone can change anything.",
        "Viewers read, traders also trade, and admins manage people and limits.",
        "team",
      ],
      [
        "Without a record, nobody knows who did what.",
        "The activity log says who signed in, placed an order or changed a setting.",
        "team",
      ],
    ],
    steps: [
      ["Make the first admin", "Done once, on the server that runs the app."],
      ["Invite people", "Send each one a link to join, with a role."],
      ["Set the limits", "An admin chooses what one order, stock and session may risk."],
      ["Work and review", "Trade on the practice account and read the activity log."],
    ],
    limits: [
      "Chats, backtests, research and drafts are private to each person.",
      "No order reaches a broker or an exchange.",
      "There is no open sign-up: an admin gives out accounts.",
    ],
    features: ["team", "paper-trading", "risk-limits", "alerts"],
  },
  admins: {
    headline: "Set the limits and see what happens",
    lead: "Manage people, sign-in, risk limits and data from one place.",
    answers: [
      [
        "Accounts of people who left stay open.",
        "Admins see every account, and can turn one off or remove it.",
        "team",
      ],
      [
        "An AI model can cost more than expected without a budget.",
        "AI use is held against caps and a budget, and admins see the cost by feature and person.",
        "assistant",
      ],
      [
        "A bad day can get worse while nobody is watching.",
        "Limits cap a session's loss, and one stop cancels waiting orders and refuses new ones.",
        "risk-limits",
      ],
    ],
    steps: [
      ["Set up sign-in", "Passwords with two-step codes, or your company's OpenID provider."],
      ["Add people", "Give each a role, and remove access when they leave."],
      ["Set risk limits", "Choose them before anyone trades."],
      ["Keep watch", "Check the status page, the activity log and the data export."],
    ],
    limits: [
      "An admin can't open another person's chats, backtests, research or drafts in the app.",
      "Whoever runs the server can reach the database.",
      "The app holds no certification.",
    ],
    features: ["team", "risk-limits", "assistant", "goals"],
  },
};
