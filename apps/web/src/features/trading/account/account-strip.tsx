import { useAccount } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { cn } from "@/lib/utils";

import { NoAccount, PaperBadges } from "./account-figures";
import { useFigures, type FigureId } from "./figures";
import { TradingState } from "./trading-state";

/** Which windows have room for each figure beside the rest of the top bar. */
const SHOWN: readonly [FigureId, string][] = [
  ["equity", "max-[379px]:hidden sm:max-[1100px]:hidden"],
  ["day", "hidden min-[1200px]:block"],
  ["open", "hidden min-[1680px]:block"],
  ["total", "hidden min-[1440px]:block"],
  ["cash", "hidden min-[1840px]:block"],
  ["exposure", "hidden min-[1840px]:block"],
  ["loss", "hidden min-[1300px]:block"],
];

/** The same while the state and the way back stand beside them. */
const SHOWN_LIMITED: readonly [FigureId, string][] = [
  ["equity", "max-xl:hidden"],
  ["day", "hidden min-[1440px]:block"],
  ["total", "hidden min-[1680px]:block"],
  ["loss", "hidden min-[1440px]:block"],
];

/** The account as a part of the top bar, with the trading state. `AccountFigures` is a row of its own. */
export function AccountStrip() {
  const { data: account, isError, refetch } = useAccount();
  // One place for all cases, so a stop that is on its way isn't lost when the account loads.
  return (
    <section
      aria-label="Paper account"
      className="flex h-12 items-center gap-2 whitespace-nowrap xl:gap-4"
    >
      {account ? (
        <>
          <PaperBadges synthetic={false} className="hidden lg:flex" />
          <LiveFigures account={account} />
        </>
      ) : isError ? (
        <NoAccount onRetry={() => void refetch()} />
      ) : (
        <p role="status" className="text-muted-foreground">
          Loading paper account
        </p>
      )}
      <TradingState account={account} />
    </section>
  );
}

function LiveFigures({ account }: { account: AccountSnapshot }) {
  const figures = useFigures(account);
  return (
    <dl className="flex items-center gap-4">
      {(account.trading_state === "ACTIVE" ? SHOWN : SHOWN_LIMITED).map(([id, className]) => {
        const { name, value, note, missing } = figures[id];
        return (
          <div key={id} title={note} className={cn("leading-tight", className)}>
            <dt className="text-2xs text-muted-foreground">{name}</dt>
            <dd className="font-medium">
              {value}
              {missing && <span className="sr-only"> {note}</span>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
