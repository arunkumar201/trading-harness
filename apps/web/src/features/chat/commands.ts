import { labelOf } from "@/lib/instrument";

export interface Command {
  /** What the menu shows, such as `/price SYMBOL`. */
  usage: string;
  help: string;
}

export const COMMANDS: readonly Command[] = [
  { usage: "/help", help: "List what you can ask" },
  { usage: "/market", help: "How the market is doing" },
  { usage: "/quote SYMBOL", help: "Newest price of a stock" },
  { usage: "/price SYMBOL", help: "Recent prices of a stock" },
  { usage: "/backtest momentum", help: "Test a strategy on past prices" },
  { usage: "/replay momentum", help: "Test it order by order, as paper trading would" },
  { usage: "/forecast SYMBOL", help: "Newest forecast, with how often such ones were right" },
  { usage: "/forecast", help: "Which stocks the model expects to rise or fall" },
  { usage: "/analyze SYMBOL", help: "Live technical reading of a stock" },
  { usage: "/scan", help: "Watched stocks ranked by that reading" },
  { usage: "/portfolio", help: "Paper cash, holdings and profit" },
  { usage: "/buy SYMBOL 10", help: "Draft a paper buy order" },
  { usage: "/sell SYMBOL 10", help: "Draft a paper sell order" },
  { usage: "/cancel ORDER_ID", help: "Cancel an open paper order" },
  { usage: "/news", help: "Latest news and events" },
  { usage: "/impacts SYMBOL", help: "Headlines that a rule links to a stock, and why" },
  { usage: "/research SYMBOL", help: "Let the research agents look into a stock" },
  { usage: "/services", help: "What is connected" },
];

/** Commands that start with what is typed, until its first space. Nothing once one is complete. */
export function matchCommands(text: string): readonly Command[] {
  if (!/^\/\S*$/.test(text)) return [];
  const typed = text.toLowerCase();
  if (COMMANDS.some(({ usage }) => usage === typed)) return [];
  return COMMANDS.filter(({ usage }) => usage.split(" ", 1)[0]?.startsWith(typed));
}

/** The text a command puts in the box, and the part to select so that typing replaces it. */
export function fillCommand(
  command: Command,
  symbol: string,
): { text: string; from: number; to: number } {
  const text = command.usage.replace("SYMBOL", symbol).replace("ORDER_ID", "");
  const from = text.indexOf(" ") + 1;
  if (from === 0) return { text, from: text.length, to: text.length };
  const end = text.indexOf(" ", from);
  return { text, from, to: end < 0 ? text.length : end };
}

export interface StarterGroup {
  title: string;
  questions: string[];
}

/**
 * First questions for an empty chat. Each one works with and without an AI model, and none changes
 * anything but the lists of backtests and research runs.
 */
export function starterGroups(symbol: string, isSample: boolean): StarterGroup[] {
  const stock = labelOf(symbol);
  // The sample in the browser understands fewer questions than the backend.
  if (isSample) {
    return [
      { title: "The market", questions: ["How is the market today?", "What is in the news?"] },
      {
        title: stock,
        questions: [`What speaks for and against ${stock}?`, `Is there a forecast for ${stock}?`],
      },
      {
        title: "Your paper account",
        questions: ["How is my portfolio doing?", `Buy 10 ${stock}`],
      },
      { title: "Longer work", questions: ["Backtest momentum", "Backtest mean reversion"] },
    ];
  }
  return [
    {
      title: "The market",
      questions: [
        "How is the market today?",
        "Which stocks look strongest now?",
        "Which stocks does the model expect to rise?",
        "What is in the news, and which stocks could it touch?",
      ],
    },
    {
      title: stock,
      questions: [
        `What speaks for and against ${stock}?`,
        `Is there a forecast for ${stock}?`,
        `Any news on ${stock}?`,
      ],
    },
    {
      title: "Your paper account",
      questions: ["How is my portfolio doing?", `Buy 10 ${stock}`, "Show my alerts"],
    },
    {
      title: "Longer work",
      questions: [
        `Research ${stock}`,
        "Backtest momentum and mean reversion",
        "Show my research reports",
      ],
    },
  ];
}

/** The same in short, for the docked panel. */
export const starters = (symbol: string): string[] => {
  const stock = labelOf(symbol);
  return [
    `What speaks for and against ${stock}?`,
    "How is the market today?",
    "Which stocks look strongest now?",
    "How is my portfolio doing?",
    "Backtest momentum",
  ];
};
