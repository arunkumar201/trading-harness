import type { GuideData, GuideStep } from "@/api/types";

interface Words {
  title: string;
  why: string;
  /** What the button says, and where it goes. */
  action: string;
  to: string;
  /** The app works without it. */
  optional?: true;
}

/** The words of each step. Which ones a person gets, and which are done, comes from the backend. */
export const STEPS: Record<GuideStep["key"], Words> = {
  admin: {
    title: "Make an admin account",
    why: "The owner password is for emergencies. An account of your own puts your name in the log.",
    action: "Make the account",
    to: "/account/users",
  },
  company: {
    title: "Say where your company is",
    why: "Its country, home market, currency and time zone are the defaults for everyone here.",
    action: "Answer",
    to: "/account/market",
  },
  admins_two_step: {
    title: "Protect every admin with two-step sign-in",
    why: "Then a stolen password alone opens nothing. It counts once every admin has it on.",
    action: "Set up two-step sign-in",
    to: "/account",
  },
  people: {
    title: "Add a colleague",
    why: "Give each person an account and the lowest role that does their job.",
    action: "Open users",
    to: "/account/users",
  },
  limits: {
    title: "Set your own risk limits",
    why: "Every paper order is checked against them. The app starts with limits that may not suit you.",
    action: "Open the limits",
    to: "/?panel=admin",
  },
  prices: {
    title: "Connect real prices",
    why: "The app starts with made-up prices. Whoever runs the server connects real ones.",
    action: "See how",
    to: "/?panel=data",
    optional: true,
  },
  model: {
    title: "Connect an AI model",
    why: "Without one the assistant answers common questions by fixed rules.",
    action: "See how",
    to: "/?panel=data",
    optional: true,
  },
  two_step: {
    title: "Turn on two-step sign-in",
    why: "A code from your phone on top of the password keeps others out of your account.",
    action: "Set it up",
    to: "/account",
  },
  watchlist: {
    title: "Choose the stocks you watch",
    why: "Add one and take out what you don’t need. The list follows you to every computer.",
    action: "Open the watchlist",
    to: "/?panel=watchlist",
  },
  question: {
    title: "Ask the assistant a question",
    why: "Try “How is the market today?”. It shows where each answer comes from.",
    action: "Open the chat",
    to: "/?panel=chat",
  },
  backtest: {
    title: "Run a backtest",
    why: "See how a simple strategy would have done on past prices, after costs.",
    action: "Open backtests",
    to: "/?panel=backtests",
  },
  order: {
    title: "Place a paper order",
    why: "Practice money only. The app checks the limits, then shows the order before you send it.",
    action: "Open the order ticket",
    to: "/?panel=trade",
  },
};

export const countSteps = ({ workspace, you }: GuideData) => {
  const steps = [...workspace, ...you].filter(({ key }) => !STEPS[key].optional);
  return {
    all: steps.length,
    done: steps.filter(({ done }) => done).length,
    next: steps.find(({ done }) => !done)?.key ?? null,
  };
};
