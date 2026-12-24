/** What was merged into the main branch, by the day it was merged. There are no version numbers yet. */
export const CHANGES: readonly { date: string; title: string; items: readonly string[] }[] = [
  {
    date: "2026-12-25",
    title: "Daily leads, events, practice trading and chat",
    items: [
      "Daily leads: up to 10 shares that rules picked, with reasons, a test of the rules on past prices and a record of past leads.",
      "An evening brief that researches the top leads, and the evening’s list by e-mail where the server can send it.",
      "One timeline for each stock: announcements, linked news and large price moves.",
      "Alerts for announcements, news and the day’s loss.",
      "Change a waiting paper order in one step. An admin can reset the practice account.",
      "At sample prices paper orders fill within seconds, also while the market is shut.",
      "Screener filters from a sentence in the chat, and strategy and forecast researchers.",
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
