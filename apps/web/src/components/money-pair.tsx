import { useId } from "react";

import type { AccountBalance, AccountSnapshot, ExchangeRate, Money } from "@/api/types";
import { formatDateTime, formatIn, formatInrWhole, formatMoney } from "@/lib/format";
import { cn } from "@/lib/utils";

import { SampleBadge } from "./sample-badge";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";

/**
 * An amount in its own currency, and what that is in rupees beside it: $10,000.00 ≈ ₹8,42,575. It
 * takes both, so that no screen can show the converted one alone. A press on it tells the rate.
 */
export function MoneyPair({
  value,
  currency,
  rate,
  whole = false,
}: {
  value: Money | number | null;
  currency: string;
  /** Rupees for one unit. Without one, as for an amount in rupees, there is nothing to add. */
  rate: ExchangeRate | undefined;
  /** Without cents and paise. */
  whole?: boolean;
}) {
  const original = formatMoney(value, currency, { whole });
  if (value === null || rate?.currency !== currency) return <>{original}</>;
  return (
    <Converted
      original={original}
      // Only to read. What the account counts with is worked out by the backend.
      rupees={Number(value) * Number(rate.rate)}
      rates={[rate]}
    />
  );
}

/** Everything in an account with several currencies: ₹10,00,000 + $10,000 ≈ ₹18,42,575. */
export function WholeAccount({
  balances,
  total,
}: {
  balances: readonly AccountBalance[];
  total: NonNullable<AccountSnapshot["total"]>;
}) {
  return (
    <Converted
      original={balances
        .map(({ equity, currency }) => formatMoney(equity, currency, { whole: true }))
        .join(" + ")}
      rupees={total.equity}
      rates={total.rates}
    />
  );
}

function Converted({
  original,
  rupees,
  rates,
}: {
  original: string;
  rupees: Money | number;
  rates: readonly ExchangeRate[];
}) {
  const titleId = useId();
  const converted = formatInrWhole(rupees);
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-1">
      <span>{original}</span>{" "}
      <Popover>
        <PopoverTrigger
          aria-label={`About ${converted}. Show the exchange rate`}
          className={cn(
            "relative z-1 rounded-xs text-xs font-normal text-muted-foreground underline decoration-dotted",
            "underline-offset-2 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          ≈ {converted}
        </PopoverTrigger>
        <PopoverContent
          align="end"
          aria-labelledby={titleId}
          className="grid w-64 gap-1.5 p-3 text-xs"
        >
          <h2 id={titleId} className="font-medium">
            Exchange rate
          </h2>
          {rates.map((rate) => (
            <Rate key={rate.currency} rate={rate} />
          ))}
        </PopoverContent>
      </Popover>
    </span>
  );
}

function Rate({ rate: { currency, rate, as_of, source, synthetic } }: { rate: ExchangeRate }) {
  return (
    <div className="grid gap-1">
      <p>
        {formatMoney(1, currency)} is {formatIn("INR", rate)}
      </p>
      <p className="text-muted-foreground">
        {as_of ? `As of ${formatDateTime(as_of, { zoneName: true })}` : "Its time is not known"}
        {source && !synthetic && `, from ${source}`}.
      </p>
      {synthetic && <SampleBadge label="Sample rate" className="justify-self-start" />}
    </div>
  );
}
