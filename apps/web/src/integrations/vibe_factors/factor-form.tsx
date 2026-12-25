import { useQueryStates } from "nuqs";
import { type ReactNode, useId } from "react";

import { errorMessage } from "@/api/client";
import { useRefusal } from "@/api/roles";
import type { FactorList } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

import { useStartFactorRun } from "./queries";
import { PARAMS } from "./url-params";

const YEARS = [1, 2, 3, 5];
const SELECT =
  "h-8 w-full rounded-md border border-input bg-card px-2 outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

interface Props {
  choices: FactorList;
  onStarted: (id: string) => void;
}

/** The choices live in the address, so a link opens the same form. */
export function FactorForm({ choices, onStarted }: Props) {
  const id = useId();
  const [params, setParams] = useQueryStates(PARAMS);
  const refusal = useRefusal("trader", "Testing factors");
  const { mutate, isPending, error } = useStartFactorRun();
  const name = params.vibe_factors_factor.trim().toLowerCase();
  const factor = choices.factors.find((item) => item.id === name);
  const sector = choices.sectors.find((item) => item === params.vibe_factors_sector) ?? "";
  const horizon = choices.horizons.includes(params.vibe_factors_horizon)
    ? params.vibe_factors_horizon
    : 5;
  const years = YEARS.includes(params.vibe_factors_years) ? params.vibe_factors_years : 3;
  return (
    <form
      aria-label="Test a factor"
      className="flex flex-col gap-2 border-b px-3 py-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!factor || isPending || refusal) return;
        mutate(
          { factor: factor.id, horizon, sector: sector || null, years },
          { onSuccess: (run) => onStarted(run.id) },
        );
      }}
    >
      <Field id={`${id}-factor`} label="Factor">
        <Input
          id={`${id}-factor`}
          list={`${id}-factors`}
          autoComplete="off"
          spellCheck={false}
          value={params.vibe_factors_factor}
          aria-invalid={!factor}
          aria-describedby={`${id}-about`}
          onChange={(event) => void setParams({ vibe_factors_factor: event.target.value })}
          className="h-8 px-2"
        />
        <datalist id={`${id}-factors`}>
          {choices.factors.map((item) => (
            <option key={item.id} value={item.id}>
              {item.themes.join(", ")}
            </option>
          ))}
        </datalist>
        <p id={`${id}-about`} className="text-xs break-words text-muted-foreground">
          {factor
            ? `${factor.name}. ${factor.themes.join(", ")}`
            : `Pick one of the ${choices.factors.length} factors, such as roc20 or std20.`}
        </p>
      </Field>
      <Field id={`${id}-horizon`} label="Return over the next">
        <select
          id={`${id}-horizon`}
          className={SELECT}
          value={horizon}
          onChange={(event) => void setParams({ vibe_factors_horizon: Number(event.target.value) })}
        >
          {choices.horizons.map((item) => (
            <option key={item} value={item}>
              {item} {item === 1 ? "session" : "sessions"}
            </option>
          ))}
        </select>
      </Field>
      <Field id={`${id}-sector`} label="Stocks">
        <select
          id={`${id}-sector`}
          className={SELECT}
          value={sector}
          onChange={(event) => void setParams({ vibe_factors_sector: event.target.value || null })}
        >
          <option value="">All stocks</option>
          {choices.sectors.map((item) => (
            <option key={item}>{item}</option>
          ))}
        </select>
      </Field>
      <Field id={`${id}-years`} label="Years of prices">
        <select
          id={`${id}-years`}
          className={SELECT}
          value={years}
          onChange={(event) => void setParams({ vibe_factors_years: Number(event.target.value) })}
        >
          {YEARS.map((item) => (
            <option key={item}>{item}</option>
          ))}
        </select>
      </Field>
      {error && !isPending && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
      <Button type="submit" size="sm" disabled={!factor || isPending || refusal !== null}>
        {isPending ? "Starting…" : "Test this factor"}
      </Button>
      {refusal && <p className="text-xs text-muted-foreground">{refusal}</p>}
    </form>
  );
}

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-xs text-muted-foreground">
        {label}
      </label>
      {children}
    </div>
  );
}
