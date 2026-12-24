import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";
import { useId, type ReactNode } from "react";

import { useApi } from "@/api/context";
import { useIsAdmin } from "@/api/roles";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { IST, zoneTitle, type NumberStyle } from "@/lib/display";
import { EXCHANGES } from "@/lib/instrument";

import { closeDialog, useDialogs } from "./dialogs";
import { returnFocus } from "./focus-return";
import { openLayouts } from "./layouts/dialog-store";
import { openLayout } from "./layouts/open-layout";
import { PRESETS } from "./layouts/presets";
import { panelTitle } from "./panels";
import { DOCK_TABS, PINNED_TABS, usePreferences, type DockTab } from "./preferences";
import {
  COLUMNS,
  DEFAULT_ARRANGEMENT,
  hiddenSections,
  hideSection,
  moveSection,
  SECTION_TITLE,
  shiftSection,
  showSection,
  type Column,
  type SectionId,
} from "./sections";
import { useCompanyDisplay } from "./use-display-sync";
import { useMediaQuery } from "./use-media-query";

const SELECT_CLASS =
  "h-7 rounded-md border border-input bg-card px-1.5 text-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50";
const COLUMN_NAME: Record<Column, string> = { left: "Left", centre: "Centre", right: "Right" };

/** Which sections show and where, the tabs under the chart, and how the workspace looks. */
export function CustomizeDialog() {
  const open = useDialogs((state) => state.open === "customize");
  const wide = useMediaQuery("(min-width: 1024px)");
  const sample = useApi().kind === "sample";
  return (
    <Dialog open={open} onOpenChange={(next) => !next && closeDialog()}>
      <DialogContent
        onCloseAutoFocus={returnFocus}
        className="max-h-[88dvh] gap-5 overflow-y-auto sm:max-w-2xl"
      >
        <DialogHeader>
          <DialogTitle>Customize</DialogTitle>
          <DialogDescription>
            Changes show at once{" "}
            {sample
              ? "and stay in this browser"
              : "and follow you to every computer where you sign in"}
            . Save a layout for each way you like to work.
          </DialogDescription>
        </DialogHeader>
        {wide ? (
          <>
            <Presets />
            <Sections />
            <DockTabs />
          </>
        ) : (
          <p className="text-muted-foreground">
            This window is too narrow for more than one section. Open the page in a wider one to
            arrange them.
          </p>
        )}
        <Look />
        <TimesAndNumbers />
        <div className="sticky -bottom-6 -mx-6 -mb-6 flex flex-wrap justify-end gap-2 border-t bg-background px-6 py-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              usePreferences.setState({
                sections: DEFAULT_ARRANGEMENT,
                dockPinned: [...PINNED_TABS],
                isArranged: true,
              })
            }
          >
            Back to the usual sections
          </Button>
          <Button
            size="sm"
            onClick={() => {
              closeDialog();
              openLayouts();
            }}
          >
            Save as a layout
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1.5">
      <h3 id={id} className="text-xs font-medium text-muted-foreground">
        {title}
      </h3>
      {children}
    </section>
  );
}

function Presets() {
  return (
    <Group title="Start from">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {PRESETS.map(({ layout, what }) => (
          <button
            key={layout.name}
            type="button"
            onClick={() => openLayout(layout)}
            className="rounded-md border px-2.5 py-2 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="block font-medium">{layout.name}</span>
            <span className="block text-xs text-muted-foreground">{what}</span>
          </button>
        ))}
      </div>
    </Group>
  );
}

function Sections() {
  const sections = usePreferences((state) => state.sections);
  const hidden = hiddenSections(sections);
  return (
    <Group title="Sections">
      <Rows name="Across the top" ids={sections.top} />
      {COLUMNS.map((column) => (
        <Rows
          key={column}
          name={`${COLUMN_NAME[column]} column`}
          column={column}
          ids={sections[column]}
        />
      ))}
      {hidden.length > 0 && <Rows name="Hidden" ids={hidden} />}
      <p className="text-xs text-muted-foreground">
        The account strip and the notice that trading is stopped always show. In the workspace, drag
        a section by the dots in its corner to move it, and the line between two sections to resize
        them. An arrow key on that line does it too.
      </p>
    </Group>
  );
}

function Rows({
  name,
  column,
  ids,
}: {
  name: string;
  /** Left out for the top and for hidden sections, which have no place to choose. */
  column?: Column;
  ids: readonly SectionId[];
}) {
  const arrange = usePreferences((state) => state.arrange);
  if (!ids.length) return null;
  return (
    <div className="rounded-md border">
      <h4 className="border-b bg-muted px-2.5 py-0.5 text-2xs text-muted-foreground">{name}</h4>
      <ul aria-label={name}>
        {ids.map((id, index) => (
          <li key={id} className="flex min-h-9 items-center gap-2 border-b px-2.5 last:border-b-0">
            <Switch
              size="sm"
              data-arrange={`${id} show`}
              aria-label={`Show ${SECTION_TITLE[id]}`}
              checked={name !== "Hidden"}
              onCheckedChange={(on) => {
                arrange((now) => (on ? showSection(now, id) : hideSection(now, id)));
                keepFocus(`${id} show`);
              }}
            />
            <span className="min-w-0 flex-1 truncate">{SECTION_TITLE[id]}</span>
            {column && (
              <>
                <select
                  aria-label={`Column of ${SECTION_TITLE[id]}`}
                  data-arrange={`${id} column`}
                  value={column}
                  className={SELECT_CLASS}
                  onChange={(event) => {
                    const to = COLUMNS.find((item) => item === event.target.value);
                    if (to) arrange((now) => moveSection(now, id, to));
                    keepFocus(`${id} column`);
                  }}
                >
                  {COLUMNS.map((item) => (
                    <option key={item} value={item}>
                      {COLUMN_NAME[item]}
                    </option>
                  ))}
                </select>
                <Movers
                  id={id}
                  title={SECTION_TITLE[id]}
                  first={index === 0}
                  last={index === ids.length - 1}
                  onMove={(by) => arrange((now) => shiftSection(now, id, by))}
                />
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The tabs under the chart. One that is off stands under More. */
function DockTabs() {
  const { dockPinned, setDockPinned } = usePreferences();
  const isAdmin = useIsAdmin();
  const allowed = DOCK_TABS.filter((id) => id !== "admin" || isAdmin);
  const pinned = dockPinned.filter((id) => allowed.includes(id));
  const rows = [...pinned, ...allowed.filter((id) => !pinned.includes(id))];

  const move = (id: DockTab, by: -1 | 1) => {
    const from = pinned.indexOf(id);
    const other = pinned[from + by];
    if (other) setDockPinned(pinned.with(from, other).with(from + by, id));
  };

  return (
    <Group title="Tabs under the chart">
      <ul aria-label="Tabs under the chart" className="rounded-md border sm:columns-2 sm:gap-0">
        {rows.map((id) => {
          const at = pinned.indexOf(id);
          const isPinned = at >= 0;
          return (
            <li key={id} className="flex h-8 break-inside-avoid items-center gap-2 px-2.5">
              <Switch
                size="sm"
                data-arrange={`${id} show`}
                aria-label={`Show ${panelTitle(id)} as a tab`}
                checked={isPinned}
                // With none the dock would be empty.
                disabled={isPinned && pinned.length === 1}
                onCheckedChange={(on) => {
                  setDockPinned(on ? [...pinned, id] : pinned.filter((item) => item !== id));
                  keepFocus(`${id} show`);
                }}
              />
              <span className="min-w-0 flex-1 truncate">{panelTitle(id)}</span>
              {isPinned ? (
                <Movers
                  id={id}
                  title={panelTitle(id)}
                  first={at === 0}
                  last={at === pinned.length - 1}
                  onMove={(by) => move(id, by)}
                />
              ) : (
                <span className="text-xs text-muted-foreground">Under More</span>
              )}
            </li>
          );
        })}
      </ul>
    </Group>
  );
}

function Movers({
  id,
  title,
  first,
  last,
  onMove,
}: {
  id: string;
  title: string;
  first: boolean;
  last: boolean;
  onMove: (by: -1 | 1) => void;
}) {
  const button = (by: -1 | 1, off: boolean) => (
    <Button
      size="icon-xs"
      variant="ghost"
      data-arrange={`${id} ${by}`}
      aria-label={`Move ${title} ${by < 0 ? "up" : "down"}`}
      // Not `disabled`, which would drop the focus of the person who moved it to the end.
      aria-disabled={off || undefined}
      className="aria-disabled:opacity-40"
      onClick={() => {
        if (off) return;
        onMove(by);
        keepFocus(`${id} ${by}`);
      }}
    >
      {by < 0 ? <ArrowUpIcon aria-hidden /> : <ArrowDownIcon aria-hidden />}
    </Button>
  );
  return (
    <span className="flex">
      {button(-1, first)}
      {button(1, last)}
    </span>
  );
}

/** A row that moves is taken out of the page for a moment, and loses the focus. */
function keepFocus(name: string): void {
  requestAnimationFrame(() =>
    document.querySelector<HTMLElement>(`[data-arrange="${name}"]`)?.focus(),
  );
}

function Look() {
  const id = useId();
  const { density, setDensity, theme, setTheme, singleKeys, setSingleKeys } = usePreferences();
  return (
    <Group title="Look and keys">
      <div className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
        <div className="flex items-center justify-between gap-2">
          <Label htmlFor={`${id}-density`}>Density</Label>
          <select
            id={`${id}-density`}
            value={density}
            className={SELECT_CLASS}
            onChange={({ target: { value } }) => {
              if (value === "auto" || value === "compact" || value === "comfortable") {
                setDensity(value);
              }
            }}
          >
            <option value="auto">Fits this device</option>
            <option value="compact">Compact</option>
            <option value="comfortable">Comfortable</option>
          </select>
        </div>
        <div className="flex items-center justify-between gap-2">
          <Label htmlFor={`${id}-theme`}>Theme</Label>
          <select
            id={`${id}-theme`}
            value={theme}
            className={SELECT_CLASS}
            onChange={({ target: { value } }) => {
              if (value === "dark" || value === "light" || value === "system") setTheme(value);
            }}
          >
            <option value="dark">Dark</option>
            <option value="light">Light</option>
            <option value="system">Same as this device</option>
          </select>
        </div>
        <div className="flex items-center justify-between gap-2">
          <Label htmlFor={`${id}-keys`}>Single keys, such as B and ?</Label>
          <Switch
            id={`${id}-keys`}
            size="sm"
            checked={singleKeys}
            onCheckedChange={setSingleKeys}
          />
        </div>
      </div>
    </Group>
  );
}

const NUMBERS: Record<NumberStyle, string> = {
  indian: "1,00,000 and 12.4 L",
  western: "100,000 and 1.2 M",
};
const STYLES = ["indian", "western"] as const satisfies readonly NumberStyle[];

/** Some browsers list India under its old name. */
const zones = (): string[] =>
  [...new Set([IST, "UTC", ...Intl.supportedValuesOf("timeZone")])]
    .filter((zone) => zone !== "Asia/Calcutta")
    .sort();

/** The first choice of each is the company's value, for someone who has no wish of their own. */
function TimesAndNumbers() {
  const { time_zone, numbers, first_market } = usePreferences((state) => state.display);
  const setDisplay = usePreferences((state) => state.setDisplay);
  const company = useCompanyDisplay();
  // One from another browser may be missing in this one's list.
  const listed = zones();
  if (time_zone && !listed.includes(time_zone)) listed.unshift(time_zone);
  return (
    <Group title="Times, numbers and market">
      <div className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
        <Choice
          label="Time zone"
          usual={company.zone}
          value={time_zone}
          choices={listed}
          onChange={(value) => setDisplay({ time_zone: value })}
        />
        <Choice
          label="Numbers"
          usual={NUMBERS[company.numbers]}
          value={numbers}
          choices={STYLES}
          words={(style) => NUMBERS[style]}
          onChange={(value) => setDisplay({ numbers: value })}
        />
        <Choice
          label="First market"
          usual={company.market}
          value={first_market}
          choices={EXCHANGES}
          onChange={(value) => setDisplay({ first_market: value })}
        />
      </div>
      <p className="text-xs text-muted-foreground">
        The chart, trading days and the deadlines of orders keep the exchange&apos;s own time,{" "}
        {zoneTitle(IST)}. The screener and the search start with the first market.
      </p>
    </Group>
  );
}

function Choice<Value extends string>({
  label,
  usual,
  value,
  choices,
  words = String,
  onChange,
}: {
  label: string;
  /** The company's value, in words. */
  usual: string;
  value: Value | null;
  choices: readonly Value[];
  words?: (value: Value) => string;
  onChange: (value: Value | null) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-center justify-between gap-2">
      <Label htmlFor={id} className="shrink-0">
        {label}
      </Label>
      <select
        id={id}
        value={value ?? ""}
        className={`${SELECT_CLASS} max-w-52 min-w-0`}
        onChange={({ target }) =>
          onChange(choices.find((choice) => choice === target.value) ?? null)
        }
      >
        <option value="">Company: {usual}</option>
        {choices.map((choice) => (
          <option key={choice} value={choice}>
            {words(choice)}
          </option>
        ))}
      </select>
    </div>
  );
}
