/** The public getting started. Commands and rules are as in README.md and CONTRIBUTING.md. */
export interface DocSection {
  id: string;
  title: string;
  text?: readonly string[];
  steps?: readonly string[];
  code?: string;
  after?: readonly string[];
}

export const DOCS: readonly DocSection[] = [
  {
    id: "run-it",
    title: "Run it on your computer",
    text: [
      "You need Git, uv, Node.js 24 and pnpm 10. The scripts work on macOS and Linux. On Windows, use WSL.",
    ],
    code: "git clone https://github.com/arunkumar201/trading-harness.git\ncd trading-harness\nscripts/setup.sh   # once, and again after new packages\nscripts/dev.sh     # then open http://localhost:3100",
    after: [
      "No computer set up? GitHub Codespaces builds and starts the whole app in the browser. It needs a GitHub account and uses its free hours or bills it. The README in the repository has the button.",
      "To run it as in production, use Docker: scripts/start.sh starts it and scripts/stop.sh stops it.",
    ],
  },
  {
    id: "first-sign-in",
    title: "Sign in the first time",
    text: ["Setup writes HARNESS_PASSWORD into .env. Sign in with it and leave the name empty."],
    steps: [
      "The app then offers to make the first admin account.",
      "Or run uv run python -m harness_api.auth create-admin. It asks for the password.",
    ],
    after: [
      "After that, an admin gives out accounts or sends links to join.",
      "In Docker the commands differ: see infra/README.md.",
    ],
  },
  {
    id: "sample-data",
    title: "Sample data",
    text: [
      "No keys are needed. Without them the app runs on made-up sample prices and says so on screen.",
      "Sample prices say nothing about a real share. Real sources are added with keys and settings in .env; .env.example lists them.",
      "For real NSE prices, follow docs/real-data.md and read NSE’s terms of use first.",
    ],
  },
  {
    id: "roles",
    title: "Who can do what",
    steps: [
      "A viewer reads.",
      "A trader also places paper orders, stops trading, and uses the chat, backtests and research.",
      "An admin also allows trading again after a stop, manages users and risk limits, and can reset the practice account.",
    ],
  },
  {
    id: "paper-order",
    title: "Place your first paper order",
    text: ["Practice money only. No order can reach a broker or an exchange."],
    steps: [
      "Press Ctrl K (⌘ K on a Mac), or the magnifying glass on a phone, and choose a share.",
      "Open the Trade panel and choose Buy or Sell, the order type and the quantity.",
      "Press “Review order”. It shows the value, the costs and what the order does to your limits.",
      "Send it with the button that names the order, or press Esc to go back.",
      "Follow it in the Orders tab. A waiting order can be cancelled or changed there.",
    ],
    after: [
      "An order never fills the moment you send it. With real prices it waits for the next close of a session.",
      "With sample prices it fills within seconds, also in a practice session while the market is shut. PRACTICE_FILLS=false stops that.",
      "An order that breaks a limit is refused, and the reason stands beside it.",
    ],
  },
  {
    id: "daily-leads",
    title: "Daily leads",
    text: [
      "The Daily Leads panel lists up to 10 shares that fixed rules picked, each with its reasons. A lead is a share to look at, not advice to buy.",
      "On sample prices the list says nothing about a real share.",
    ],
  },
];
