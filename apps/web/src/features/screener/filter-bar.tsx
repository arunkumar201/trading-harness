import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Toggle } from "@/components/ui/toggle";
import { INDIAN_EXCHANGES } from "@/lib/instrument";

import { PRESETS, togglePreset, type Filters, type PresetId, type Sort } from "./screen";
import { LONGEST_TEXT } from "./url-params";

const ALL = "all";
const HINTS: Partial<Record<PresetId, string>> = {
  near_high: "Within 5% of the 52 week high",
  high_volume: "Against the average of the 20 sessions before",
  high_delivery: "Over 60% of the traded shares were delivered",
};

interface Props {
  filters: Filters;
  sectors: readonly string[];
  /** Whether any stock has a delivery share to filter by. */
  hasDelivery: boolean;
  onChange: (filters: Filters, sort?: Sort) => void;
}

export function FilterBar({ filters, sectors, hasDelivery, onChange }: Props) {
  const onPreset = (id: PresetId) => {
    const presets = togglePreset(filters.presets, id);
    const turnedOn = presets.includes(id);
    onChange(
      { ...filters, presets },
      turnedOn ? PRESETS.find((preset) => preset.id === id)?.sort : undefined,
    );
  };

  return (
    <div className="shrink-0 border-b">
      <div className="flex flex-wrap border-b @sm:h-8 @sm:flex-nowrap">
        <input
          type="search"
          aria-label="Filter by symbol or company"
          placeholder="Symbol or company"
          autoComplete="off"
          spellCheck={false}
          maxLength={LONGEST_TEXT}
          value={filters.text}
          onChange={(event) => onChange({ ...filters, text: event.target.value })}
          className="h-8 min-w-0 basis-full border-b bg-transparent px-3 outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-ring @sm:h-auto @sm:flex-1 @sm:basis-0 @sm:border-b-0"
        />
        <FilterSelect
          label="Exchange"
          all="All"
          options={INDIAN_EXCHANGES}
          value={filters.exchange}
          onChange={(exchange) => onChange({ ...filters, exchange })}
        />
        <FilterSelect
          label="Sector"
          all="All sectors"
          options={sectors}
          value={filters.sector}
          onChange={(sector) => onChange({ ...filters, sector })}
        />
      </div>
      <div
        role="group"
        aria-label="Quick filters"
        className="flex [scrollbar-width:none] gap-1 overflow-x-auto px-2 py-1.5 @2xl:flex-wrap"
      >
        {PRESETS.map(({ id, label }) => {
          const pressed = filters.presets.includes(id);
          const isEmpty = id === "high_delivery" && !hasDelivery;
          return (
            <Toggle
              key={id}
              variant="outline"
              pressed={pressed}
              // A link or a saved screen can turn it on, and then it must turn off again.
              disabled={isEmpty && !pressed}
              onPressedChange={() => onPreset(id)}
              title={isEmpty ? "No delivery data is loaded" : HINTS[id]}
              className="h-6 min-w-0 shrink-0 border-border px-2 text-xs shadow-none hover:text-foreground data-[state=on]:border-primary data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
            >
              {label}
            </Toggle>
          );
        })}
      </div>
    </div>
  );
}

/** One of the options, or null for all of them. */
function FilterSelect<T extends string>({
  label,
  all,
  options,
  value,
  onChange,
}: {
  label: string;
  all: string;
  options: readonly T[];
  value: T | null;
  onChange: (value: T | null) => void;
}) {
  return (
    <Select
      value={value ?? ALL}
      onValueChange={(next) => onChange(options.find((option) => option === next) ?? null)}
    >
      <SelectTrigger
        size="sm"
        aria-label={label}
        className="flex-1 rounded-none border-0 border-l border-border px-2.5 shadow-none focus-visible:ring-0 focus-visible:inset-ring-2 focus-visible:inset-ring-ring data-[size=sm]:h-8 @sm:max-w-[45%] @sm:flex-none dark:bg-transparent"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper" align="end">
        <SelectItem value={ALL}>{all}</SelectItem>
        {options.map((option) => (
          <SelectItem key={option} value={option}>
            {option}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
