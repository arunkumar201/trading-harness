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
  { usage: "/analyze SYMBOL", help: "Live technical reading of a stock" },
  { usage: "/scan", help: "Watched stocks ranked by that reading" },
  { usage: "/portfolio", help: "Paper cash, holdings and profit" },
  { usage: "/buy SYMBOL 10", help: "Draft a paper buy order" },
  { usage: "/sell SYMBOL 10", help: "Draft a paper sell order" },
  { usage: "/cancel ORDER_ID", help: "Cancel an open paper order" },
  { usage: "/news", help: "Latest news and events" },
  { usage: "/impacts SYMBOL", help: "Headlines that a rule links to a stock, and why" },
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

/** First questions for an empty chat. None of them changes anything but the list of backtests. */
export function starters(mode: "gemini" | "commands" | undefined, symbol: string): string[] {
  if (mode !== "gemini") {
    return [
      `/price ${symbol}`,
      `/forecast ${symbol}`,
      "/market",
      "/portfolio",
      "/backtest momentum",
    ];
  }
  return [
    `What is the price of ${symbol}, and how has it moved today?`,
    `What speaks for and against ${symbol} now?`,
    "Which sectors lead the market today?",
    "How is my paper portfolio doing?",
    "Backtest momentum and compare it with the benchmark",
  ];
}
