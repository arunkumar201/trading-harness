/** What each feature page says. Every "can" line was checked against the code that does it. */
export interface FeatureContent {
  lead: string;
  can: readonly string[];
  cannot: readonly string[];
  related: readonly string[];
}

export const CONTENT: Record<string, FeatureContent> = {
  "market-desk": {
    lead: "One screen for the shares you follow: watchlists, a chart, a screener and the day's movers.",
    can: [
      "Keep several watchlists, saved with your account.",
      "Read a chart with moving averages, volume, RSI and MACD, and draw your own levels on it.",
      "Filter the screener by name, exchange, sector and quick filters such as RSI under 30 or near the 52-week high, and save the view under a name.",
      "See which shares moved the most.",
    ],
    cannot: [
      "Prices are made up until a real source is connected, and the screen says so.",
      "NSE's end-of-day files can be collected. There is no live price feed.",
      "It doesn't tell you what to buy or sell.",
    ],
    related: ["paper-trading", "alerts", "news"],
  },
  "paper-trading": {
    lead: "Place orders with practice money and follow what happens to them.",
    can: [
      "Send market, limit and stop-loss orders, and review the value, costs and limits first.",
      "Follow waiting and filled orders, and cancel or change a waiting one.",
      "As an admin, start the practice account again with the cash you choose.",
      "See positions, holdings and how the paper account has performed.",
      "Share one paper account across the workspace, with each action recorded.",
    ],
    cannot: [
      "No order reaches a broker or an exchange.",
      "With sample prices an order fills within seconds. With real prices it waits for the close of a session.",
      "Shares can't be sold on the day they were bought.",
      "A real trade can fill at another price, or not at all, so paper results are not real results.",
    ],
    related: ["risk-limits", "backtests", "assistant"],
  },
  "risk-limits": {
    lead: "Every paper order is checked in code before it is accepted, whoever or whatever asked for it.",
    can: [
      "Cap the value and quantity of one order, and the share of one stock and one sector.",
      "Cap the number of open positions and the loss in one session.",
      "Stop all trading at once. Waiting orders are cancelled and new ones refused.",
      "See each limit and how much of it is used. A refused order shows the reason.",
    ],
    cannot: [
      "The limits cover this paper account only. They can't protect trades you place elsewhere.",
      "The assistant can't change or skip a limit.",
      "Only an admin changes limits, or allows trading again after a stop.",
    ],
    related: ["paper-trading", "team", "assistant"],
  },
  research: {
    lead: "Ask for a report on one share and see where each claim in it came from.",
    can: [
      "Seven researchers look at price, market, company, news, risk, a simple strategy test and the saved forecasts.",
      "With a Gemini key, a reviewer checks the claims, and you can have a bull and a bear argue over those that passed.",
      "Each claim cites its source.",
      "Keep past runs. Your research is private to you.",
    ],
    cannot: [
      "A report never says buy or sell.",
      "Without an AI model key, the run collects facts but writes less analysis.",
      "With sample data, the report is about made-up figures.",
    ],
    related: ["news", "forecasts", "assistant"],
  },
  backtests: {
    lead: "Try a rule on past prices and see the result after charges.",
    can: [
      "Run momentum, mean reversion or equal-weight rules over dates you choose.",
      "Take off brokerage and taxes with the rates of Zerodha, Upstox, Fyers, Dhan or a full-service broker.",
      "Runs go through the paper order engine, with whole shares and the standard risk limits.",
      "Read the result beside a benchmark, and compare two runs.",
      "Be warned when a rule read future prices, and see when a risk limit stopped a run.",
    ],
    cannot: [
      "A good backtest doesn't mean that the same trades would make money later.",
      "You choose from the built-in rules. You can't upload your own code.",
      "On sample prices a result says nothing about a real share.",
    ],
    related: ["paper-trading", "risk-limits", "forecasts"],
  },
  forecasts: {
    lead: "Estimates for a share, shown next to how often earlier estimates were right.",
    can: [
      "See a chance of a gain over the sessions ahead that you choose.",
      "Check the track record of the model before you rely on a number.",
      "Look at how the model ranks all shares.",
      "Read a technical view of past prices, worked out by fixed rules.",
    ],
    cannot: [
      "Forecasts are often wrong. They are not investment advice.",
      "A chance is before costs.",
      "With few finished forecasts, the track record says little, and the app says so.",
      "With real prices no model comes with the app. Whoever runs the server has to add one.",
    ],
    related: ["research", "backtests", "alerts"],
  },
  alerts: {
    lead: "Set a condition once and be told when it happens.",
    can: [
      "Watch a price, a day change, a jump in volume, or RSI, moving average and MACD levels.",
      "Hear of new company announcements, news on a share, or a large loss in a day on the paper account.",
      "Read messages in the app, or send them to e-mail, Telegram or a webhook that an admin set up.",
      "Share alerts with everyone in the workspace.",
    ],
    cannot: [
      "An alert is a message, not an order.",
      "With real daily prices, price alerts are checked once each evening, not live.",
      "Made-up sample headlines never fire a news alert.",
      "Delivery outside the app depends on services you set up.",
    ],
    related: ["market-desk", "news", "goals"],
  },
  news: {
    lead: "Headlines and company announcements, tied to the shares they may bear on.",
    can: [
      "Filter headlines and announcements by share.",
      "See which shares an event is linked to, and why.",
      "Keep the source beside each item.",
      "Add world events from a WorldMonitor server that you run.",
      "Have NSE's company announcements load by themselves, once the server is set to do it.",
    ],
    cannot: [
      "With sample prices and no source connected, headlines are made up and marked. Beside real prices none are made up.",
      "A link between an event and a share is an estimate, not a fact.",
      "Headlines belong to their publishers.",
    ],
    related: ["research", "alerts", "market-desk"],
  },
  assistant: {
    lead: "Ask in plain words about the market, a share or your paper account.",
    can: [
      "See each step it took and the data it used.",
      "Have it draft a paper order. It is sent only when you press the button on the card, within 5 minutes.",
      "Ask for the latest leads, how past leads did, or what happened to a share.",
      "Give it instructions and facts to remember, and attach files to a question.",
      "Let your own assistant read your workspace over MCP, with a key that can't trade.",
    ],
    cannot: [
      "It can't send an order by itself, or change limits, users or settings.",
      "Without an AI model it answers common questions by fixed rules.",
      "Its answers can be wrong. Check them before you rely on them.",
    ],
    related: ["goals", "paper-trading", "research"],
  },
  goals: {
    lead: "Tell the assistant what to look at, and when. It writes you a report each time.",
    can: [
      "Write a goal in your own words, with a time, days and a last day.",
      "Run it at once with Run now.",
      "Accept suggestions for alerts or your watchlist, one card at a time.",
      "Keep your goals and reports private to you.",
    ],
    cannot: [
      "A goal only reads. It can't draft or place an order, stop trading or change a limit.",
      "Nothing it suggests happens until you press it.",
    ],
    related: ["assistant", "alerts", "research"],
  },
  team: {
    lead: "Give each person the right role, and keep a record of what was done.",
    can: [
      "Three roles: viewer, trader and admin.",
      "Sign in with a password and a code from an authenticator app, or with your company's sign-in.",
      "Invite people with a link, and end their sessions when they leave.",
      "Keep an activity log that whoever runs the server can check for changed or removed entries, and export your data.",
    ],
    cannot: [
      "No security certification is claimed.",
      "Company sign-in needs setup on the server.",
      "Whoever runs the server can reach everything that is stored.",
    ],
    related: ["risk-limits", "paper-trading", "goals"],
  },
  "daily-leads": {
    lead: "After each session, a short list of NSE shares worth a closer look, with reasons for and against.",
    can: [
      "See up to ten leads: a breakout on unusual volume, or a company announcement with a price rise.",
      "Read why each was picked, what speaks against it and the price that would prove it wrong.",
      "Look back at past leads after 5 and 20 sessions, beside the average stock and after charges.",
      "As a trader, test the rule behind a lead on past prices.",
      "Read an evening brief on the top leads. With an AI model, it weighs the evidence.",
    ],
    cannot: [
      "A lead is a share to look at, not advice to buy. It drafts and places no order.",
      "With sample prices the leads and their record are made up.",
      "Below 100 finished results, the app says there are too few to judge.",
    ],
    related: ["research", "stock-timeline", "market-desk"],
  },
  "stock-timeline": {
    lead: "What happened to one share in the last 90 days, newest first, in one list.",
    can: [
      "Open a share and read its announcements, linked news and price moves of 5% or more.",
      "See the source of each item, and follow its link where there is one.",
      "Ask the assistant for the same timeline.",
    ],
    cannot: [
      "Two things on one day don't show that one caused the other.",
      "A rule links news to a share, and the link can be wrong.",
      "Made-up items are marked as samples, and none are shown beside real prices.",
    ],
    related: ["news", "alerts", "daily-leads"],
  },
};
