import { ChevronDownIcon } from "lucide-react";

import { useInstruments, useMarkets } from "@/api/queries";
import type { MarketNow } from "@/api/types";
import { hoursText, StateDot, stateText } from "@/components/market-state";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { countryName } from "@/lib/format";
import { COUNTRIES, countryOf, type Country } from "@/lib/instrument";

import { shareOf, usePreferences } from "./preferences";

interface Choice {
  country: Country;
  name: string;
  /** The first exchange there. The others of a country keep the same hours. */
  market: MarketNow;
}

/** The countries that the company can trade in, or none with India alone. */
function useChoices(): Choice[] {
  const markets = useMarkets();
  return COUNTRIES.flatMap((country) => {
    const market = markets.find((one) => one.country === country);
    return market ? [{ country, name: countryName(country), market }] : [];
  });
}

/** The market on screen is that of the share on screen, so another one brings a share of its own. */
function useMarket(): [Country, (country: Country) => void] {
  const country = usePreferences(({ symbol }) => countryOf(symbol));
  const priced = useInstruments().data?.instruments;
  const choose = (next: Country) => {
    const share = shareOf(next, priced?.map(({ symbol }) => symbol) ?? []);
    if (next !== country && share) usePreferences.setState({ symbol: share });
  };
  return [country, choose];
}

/** Which market is on screen, and whether it is open. Not there while there is only India. */
export function MarketPicker() {
  const choices = useChoices();
  const [country] = useMarket();
  const now = choices.find((one) => one.country === country);
  if (!now) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        {/* On a phone it is in "More actions". */}
        <Button
          variant="ghost"
          size="sm"
          className="hidden h-8 min-w-0 shrink gap-1.5 px-2 font-normal sm:inline-flex"
        >
          <StateDot market={now.market} />
          <span className="sr-only">Market: </span>
          <span className="truncate text-xs">
            {now.name}
            {/* Narrower, the ticket and the menu say it. */}
            <span className="text-muted-foreground max-xl:sr-only">, {stateText(now.market)}</span>
          </span>
          <ChevronDownIcon aria-hidden className="size-3.5 text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-w-[calc(100vw-1rem)]">
        <MarketItems />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The choice itself, for a menu. */
export function MarketItems() {
  const choices = useChoices();
  const [country, choose] = useMarket();
  if (!choices.length) return null;
  return (
    <>
      <DropdownMenuLabel>Market</DropdownMenuLabel>
      <DropdownMenuRadioGroup value={country}>
        {choices.map(({ country: id, name, market }) => (
          <DropdownMenuRadioItem key={id} value={id} onSelect={() => choose(id)}>
            <span className="grid">
              <span>{name}</span>
              <span className="text-xs text-muted-foreground">{hoursText(market)}</span>
            </span>
          </DropdownMenuRadioItem>
        ))}
      </DropdownMenuRadioGroup>
    </>
  );
}
