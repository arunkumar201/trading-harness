/** What was merged into the main branch, by the day of the change. There are no version numbers yet. */
export const CHANGES: readonly { date: string; title: string; items: readonly string[] }[] = [
  {
    date: "2026-12-25",
    title: "Chat and pages",
    items: [
      "Add files to a question, by button, drop or paste, and type by voice.",
      "See a research plan and approve it before the run starts.",
      "The chat can suggest a schedule, which only you save. It can run on several weekdays.",
      "Edit your last question. Choose what the sidebar shows.",
      "One layout for settings pages, and one top bar with search.",
    ],
  },
  {
    date: "2026-12-24",
    title: "Teams, assistant and security",
    items: [
      "Organisations, links to join, and a paper account for each organisation.",
      "Two-step sign-in, company sign-in and e-mail links for forgotten passwords.",
      "Assistant instructions, skills and tool switches, and a page to approve its drafts.",
      "Goals that the assistant reads up on each day or week.",
      "Broker connections that only read, with practice brokers so far, and keys so your own assistant can read over MCP.",
      "First steps, status, data downloads and account closure.",
      "Named watchlists, saved screens and a redesigned workspace.",
    ],
  },
  {
    date: "2026-12-23",
    title: "Trading safety, data and research",
    items: [
      "Stop all paper trading with one press, and see the trading state at all times.",
      "Roles with an admin screen, risk panel and activity log.",
      "Screener, news with the shares it touches, and NSE announcements.",
      "Forecasts shown with their track record.",
      "Backtests run in the background and can be compared.",
    ],
  },
  {
    date: "2026-12-22",
    title: "First version",
    items: [
      "Paper trading with chat orders that you confirm or dismiss.",
      "NSE and BSE market data package, with sample prices when no source is connected.",
      "Backtests with exchange charges, research reports with cited sources, and alerts.",
      "A resizable workspace with a command palette and password sign-in.",
    ],
  },
];
