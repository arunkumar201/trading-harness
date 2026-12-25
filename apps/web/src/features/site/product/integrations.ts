/** Only what the code has. `setup` says what must be done first, or is left out when it is built in. */
export interface Integration {
  name: string;
  does: string;
  setup?: string;
}

export interface IntegrationGroup {
  /** Its address on the page, for the links at the top. */
  id: string;
  title: string;
  lead: string;
  items: readonly Integration[];
}

export const INTEGRATIONS: readonly IntegrationGroup[] = [
  {
    id: "data",
    title: "Prices and data",
    lead: "Where prices, news and world events can come from.",
    items: [
      { name: "Sample market", does: "Made-up prices and news, marked as samples everywhere." },
      {
        name: "NSE daily prices",
        does: "Collects the exchange's end-of-day file each evening.",
        setup:
          "An operator turns it on, and sets MARKET_PROVIDER=bhavcopy for the screens to show these prices. Check NSE's terms first.",
      },
      {
        name: "BSE daily prices",
        does: "Collects the exchange's end-of-day file. The screens show NSE prices.",
        setup: "An operator turns it on. Check BSE's terms first.",
      },
      {
        name: "NSE company announcements",
        does: "Loads what companies told NSE, for news, alerts, leads and each share's timeline.",
        setup: "An operator sets ANNOUNCEMENTS_SYNC=true. Check NSE's terms first.",
      },
      {
        name: "OpenBB macro data",
        does: "US rates, oil and gas, the rupee and inflation from FRED.",
        setup: "Needs a FRED key and a separate OpenBB server.",
      },
      {
        name: "WorldMonitor",
        does: "World events and quotes, linked to Indian shares.",
        setup: "Runs as a separate server that you start.",
      },
    ],
  },
  {
    id: "ai",
    title: "AI and models",
    lead: "What writes answers and analysis, and what trains forecasts.",
    items: [
      {
        name: "Gemini",
        does: "Answers in the chat and writes research analysis.",
        setup: "Needs your own Gemini API key.",
      },
      {
        name: "Your own assistant, over MCP",
        does: "Reads your workspace with a key you make. It can't trade or change anything.",
        setup: "Make a key under Account, Assistants.",
      },
      {
        name: "LightGBM forecasts",
        does: "Trains the forecast models and tests them against simple rules.",
      },
      {
        name: "MLflow",
        does: "Keeps the settings and scores of each training run.",
        setup: "Needs an MLflow server.",
      },
    ],
  },
  {
    id: "alerts",
    title: "Alerts and sign-in",
    lead: "How messages reach you, and how people get in.",
    items: [
      {
        name: "E-mail",
        does: "Sends alerts, and the evening's leads to people who turn that on.",
        setup: "Needs a mail server.",
      },
      {
        name: "Telegram",
        does: "Sends alerts to a chat.",
        setup: "An admin adds it under Account, Where alerts go.",
      },
      {
        name: "Webhook",
        does: "Posts alerts to your own address.",
        setup: "An admin adds it under Account, Where alerts go.",
      },
      {
        name: "Company sign-in",
        does: "People sign in with your company's OpenID provider.",
        setup: "Needs setup on the server and with your provider.",
      },
    ],
  },
  {
    id: "brokers",
    title: "Brokers",
    lead: "Practice data only. Nothing here can place a real order.",
    items: [
      {
        name: "Practice brokers",
        does: "Show how holdings from a broker would look. No real broker is connected, and no order can be placed.",
      },
    ],
  },
];
