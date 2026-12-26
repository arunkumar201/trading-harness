import { useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useCompanySettings, useUsShares } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { CompanySettings, CompanySettingsChange } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Section } from "@/components/section";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { IST } from "@/lib/display";
import { countryName, currencyName } from "@/lib/format";

const LABELS = {
  country: "Country",
  home_market: "Home market",
  currency: "Base currency",
  time_zone: "Time zone",
} as const satisfies Record<keyof CompanySettingsChange, string>;
const FIELDS = ["country", "home_market", "currency", "time_zone"] as const;

/** "IN" is India, and "INR" is Indian Rupee (INR). */
function words(field: keyof CompanySettingsChange, value: string, { markets }: CompanySettings) {
  switch (field) {
    case "country":
      return countryName(value);
    case "currency":
      return currencyName(value);
    case "home_market": {
      const market = markets.find(({ code }) => code === value);
      return market ? `${value}, ${market.name}` : value;
    }
    case "time_zone":
      return value === IST ? "India time (Asia/Kolkata)" : value.replaceAll("_", " ");
  }
}

export function MarketPage() {
  const refusal = useRefusal("admin", "Changing these");
  const { data, error, refetch } = useCompanySettings();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the country and market" />;
  }
  if (!refusal) {
    return (
      <>
        <Settings saved={data} />
        <UsSharesSwitch />
      </>
    );
  }
  return (
    <Section title="Your company" about={refusal}>
      <dl className="grid gap-3 sm:grid-cols-2">
        {FIELDS.map((field) => (
          <div key={field}>
            <dt className="text-muted-foreground">{LABELS[field]}</dt>
            <dd className="font-medium">{words(field, data[field], data)}</dd>
          </div>
        ))}
      </dl>
    </Section>
  );
}

function Settings({ saved }: { saved: CompanySettings }) {
  const api = useApi();
  const queries = useQueryClient();
  const id = useId();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [chosen, setChosen] = useState<CompanySettingsChange>({
    country: saved.country,
    home_market: saved.home_market,
    currency: saved.currency,
    time_zone: saved.time_zone,
  });
  const [isSaved, setIsSaved] = useState(false);

  const there = saved.markets.filter(({ country }) => country === chosen.country);
  const choices: Record<keyof CompanySettingsChange, string[]> = {
    country: [...new Set(saved.markets.map(({ country }) => country))],
    home_market: there.map(({ code }) => code),
    currency: [...new Set(there.map(({ currency }) => currency))],
    time_zone: [...new Set(there.map(({ time_zone }) => time_zone))],
  };
  const choose = (field: keyof CompanySettingsChange, value: string) => {
    setIsSaved(false);
    const first = saved.markets.find(({ country }) => country === value);
    setChosen(
      field === "country" && first
        ? {
            country: value,
            home_market: first.code,
            currency: first.currency,
            time_zone: first.time_zone,
          }
        : { ...chosen, [field]: value },
    );
  };
  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setIsSaved(false);
    const done = await action.run(async () => {
      queries.setQueryData(keys.companySettings, await api.setCompanySettings(chosen));
      await queries.invalidateQueries({ queryKey: keys.guide });
    });
    setIsSaved(done);
  };
  const onlyOne = (field: keyof CompanySettingsChange, name: string) =>
    choices[field].length === 1 ? `Only ${name} is open for now.` : null;
  const hints: Partial<Record<keyof CompanySettingsChange, string | null>> = {
    country: onlyOne("country", words("country", chosen.country, saved)),
    home_market: onlyOne("home_market", chosen.home_market),
    currency:
      saved.currency_locked ?? "It can’t change any more once the company has made a paper trade.",
  };

  return (
    <Section
      title="Your company"
      about="Check these four and save them, also when they are right already. The activity log keeps each change."
    >
      <form
        aria-label="Country and market"
        aria-busy={action.busy}
        onSubmit={(event) => void submit(event)}
        className="grid max-w-xl gap-4"
      >
        {FIELDS.map((field) => (
          <div key={field} className="grid gap-1.5">
            <Label htmlFor={`${id}-${field}`}>{LABELS[field]}</Label>
            <Select
              disabled={field === "currency" && saved.currency_locked !== null}
              value={chosen[field]}
              onValueChange={(value) => choose(field, value)}
            >
              <SelectTrigger
                id={`${id}-${field}`}
                aria-describedby={hints[field] ? `${id}-${field}-hint` : undefined}
                className="w-full"
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent position="popper">
                {choices[field].map((value) => (
                  <SelectItem key={value} value={value}>
                    {words(field, value, saved)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {hints[field] && (
              <p id={`${id}-${field}-hint`} className="text-muted-foreground">
                {hints[field]}
              </p>
            )}
          </div>
        ))}
        <Button ref={button} type="submit" disabled={action.busy} className="w-fit">
          {action.busy ? "Saving" : "Save"}
        </Button>
      </form>
      {isSaved && <p role="status">Saved. This counts for everyone in your company.</p>}
      <ActionResult action={action} button={button} />
    </Section>
  );
}

/** Made-up US shares for the whole company. Not there on a server that has none to offer. */
function UsSharesSwitch() {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [said, setSaid] = useState<string | null>(null);
  const { data } = useUsShares();
  if (!data || (!data.available && !data.on)) return null;
  const { on, available, why_not } = data;

  const change = async () => {
    setSaid(null);
    const done = await action.run(async () => {
      queries.setQueryData(keys.usShares, await api.setUsShares(!on));
      // Shares, prices, search, the account: nearly everything on the screen can have changed.
      void queries.invalidateQueries();
    });
    if (done) setSaid(on ? "US shares are off." : "US shares are on. Search for one to begin.");
  };

  return (
    <Section
      title="US shares"
      about={
        on
          ? "On for everyone in your company. Switched off, waiting US orders are cancelled. The dollars and the US shares stay in each account, and can’t be traded until this is on again."
          : "Practise with made-up US shares beside the Indian ones. Each paper account gets 10,000 made-up dollars, once. The risk limits stay in rupees and count both."
      }
    >
      {!available && why_not && <p className="text-muted-foreground">{why_not}</p>}
      <Button
        ref={button}
        variant={on ? "outline" : "default"}
        disabled={action.busy}
        className="w-fit"
        onClick={() => void change()}
      >
        {action.busy ? "Saving" : on ? "Switch US shares off" : "Switch US shares on"}
      </Button>
      {said && <p role="status">{said}</p>}
      <ActionResult action={action} button={button} />
    </Section>
  );
}
