import type { ReactNode } from "react";

import { useRisk } from "@/api/queries";
import type { AccountSnapshot, LimitUse } from "@/api/types";
import { formatInr, formatInrWhole, formatPercent, formatSignedInr, toneClass } from "@/lib/format";
import { useWatchSymbols } from "@/live/hooks";
import { cn } from "@/lib/utils";

import { useDayStart } from "./day-start";
import { percentOf, toPaise, toRupees } from "./paise";
import { costOf, useLiveHoldings } from "./use-live-holdings";

export const FIGURES = ["equity", "day", "open", "total", "cash", "exposure", "loss"] as const;
export type FigureId = (typeof FIGURES)[number];

export interface Figure {
  name: string;
  value: ReactNode;
  /** What the figure is, or why there is none. */
  note: string;
  missing?: boolean;
  /** Why there is none, in a word or two that stand beside the dash. */
  short?: string;
}

/** From here on a limit is close enough to say so. */
export const CLOSE_PCT = 80;

/**
 * The account at live prices. Every figure is worked out from what the backend sent and the prices on
 * the screen, and one that can't be is `–` with the reason in its note.
 */
export function useFigures(account: AccountSnapshot): Record<FigureId, Figure> {
  const { positions } = account;
  useWatchSymbols(positions.map(({ symbol }) => symbol));
  const holdings = useLiveHoldings(positions);
  const start = useDayStart(account);
  const risk = useRisk();

  const cash = toPaise(account.cash);
  const cost = positions.reduce((sum, position) => sum + costOf(position), 0);
  // Cash held for waiting orders is still in `cash`, so nothing is missing or counted twice.
  const equity = cash + holdings;
  const opened = toPaise(account.starting_cash);
  const before = start.equity === null ? null : toPaise(start.equity);
  const loss = risk.data?.limits.find(({ name }) => name === "max_daily_loss");

  return {
    equity: {
      name: "Equity",
      value: formatInrWhole(toRupees(equity)),
      note: `${formatInr(toRupees(equity))}. Cash and shares at the prices on the screen.`,
    },
    day:
      start.equity === null || before === null
        ? {
            name: "Day P&L",
            value: "–",
            note: start.reason ?? "",
            missing: true,
            ...(start.equity === null ? { short: start.short } : {}),
          }
        : {
            name: "Day P&L",
            value: <Change paise={equity - before} base={before} />,
            note: `Against ${formatInr(start.equity)} at the last close, after charges.`,
          },
    open: {
      name: "Open P&L",
      value: <Change paise={holdings - cost} base={cost} />,
      note: "On the shares held now, before charges.",
    },
    total: {
      name: "Total P&L",
      value: <Change paise={equity - opened} base={opened} />,
      note: `Since the account opened with ${formatInr(account.starting_cash)}, after charges.`,
    },
    cash: {
      name: "Cash",
      value: formatInrWhole(account.cash),
      note: `${formatInr(account.cash)}. Part of it can be held for waiting buys.`,
    },
    exposure: {
      name: "Exposure",
      value: formatPercent(percentOf(holdings, equity), { signed: false }),
      note: "The shares held, as a part of equity. Waiting buys are not in it.",
    },
    loss: lossFigure(loss, risk.data ? "there" : risk.isError ? "failed" : "loading"),
  };
}

function lossFigure(limit: LimitUse | undefined, limits: "loading" | "failed" | "there"): Figure {
  const name = "Daily loss used";
  if (!limit || limit.used === null || limit.used_pct === null) {
    const why = {
      loading: "Loading the limits.",
      failed: "The limits did not load.",
      there: "The account has no daily loss limit.",
    };
    return { name, value: "–", note: why[limits], missing: true };
  }
  const share = limit.used_pct;
  const amounts = `${formatInr(limit.used)} of ${formatInr(limit.limit)}.`;
  const state = share >= 100 ? " Limit reached." : share >= CLOSE_PCT ? " Close to the limit." : "";
  return {
    name,
    value: (
      <span className={cn(state && "text-destructive")}>
        {formatPercent(share, { signed: false })}
      </span>
    ),
    note: `${amounts}${state}`,
  };
}

/**
 * An amount and its share of `base`. The sign says up or down, so colour is never alone. One text, so
 * that a price change touches one part of the page and not two.
 */
export function Change({ paise, base }: { paise: number; base: number }) {
  return (
    <span className={toneClass(paise)}>
      {`${formatSignedInr(toRupees(paise))} ${formatPercent(percentOf(paise, base))}`}
    </span>
  );
}
