import { useId } from "react";

import type { SettingField } from "@/api/types";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

import { type Draft, problemOf } from "./settings";

interface Props {
  fields: readonly SettingField[];
  draft: Draft;
  disabled: boolean;
  onChange: (name: string, value: boolean | string) => void;
}

/** A form made from the settings that the backend describes. */
export function SettingsFields({ fields, draft, disabled, onChange }: Props) {
  const id = useId();
  return fields.map((field) => {
    const value = draft[field.name] ?? "";
    const problem = problemOf(field, value);
    const htmlFor = `${id}-${field.name}`;
    const common = {
      id: htmlFor,
      disabled,
      "aria-invalid": problem ? true : undefined,
      "aria-describedby": field.description || problem ? `${htmlFor}-note` : undefined,
    };
    return (
      <div key={field.name} className="grid gap-1.5">
        <Label htmlFor={htmlFor}>{field.title}</Label>
        {typeof value === "boolean" ? (
          <Switch
            {...common}
            checked={value}
            onCheckedChange={(next) => onChange(field.name, next)}
          />
        ) : field.choices ? (
          <select
            {...common}
            value={value}
            onChange={(event) => onChange(field.name, event.target.value)}
            className="h-8 rounded-md border border-input bg-card px-2 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
          >
            {field.choices.map((choice) => (
              <option key={choice}>{choice}</option>
            ))}
          </select>
        ) : (
          <Input
            {...common}
            autoComplete="off"
            inputMode={field.type === "number" || field.type === "integer" ? "decimal" : undefined}
            value={value}
            onChange={(event) => onChange(field.name, event.target.value)}
            className="h-8"
          />
        )}
        {(problem || field.description || field.type === "array") && (
          <p
            id={`${htmlFor}-note`}
            className={problem ? "text-xs text-destructive" : "text-xs text-muted-foreground"}
          >
            {problem ?? field.description ?? "Separate them with commas."}
          </p>
        )}
      </div>
    );
  });
}
