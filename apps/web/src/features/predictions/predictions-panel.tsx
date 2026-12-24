import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { EmptyState } from "@/components/panel-states";
import { sessionsText } from "@/lib/forecast-words";
import { isIndex } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { RankingsView } from "./rankings-view";
import { StockView } from "./stock-view";
import { HORIZONS, useHorizon, useView, VIEWS } from "./url-params";

const TITLES = { stock: "This stock", rankings: "Rankings" } as const;

/**
 * The AI view: what the models and the technical reading say about the selected stock, or how the
 * models rank all of them. No chance of a model shows without how often that model was right.
 */
export function PredictionsPanel() {
  const symbol = usePreferences((state) => state.symbol);
  const [view] = useView();
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <Controls />
      {/* Another stock starts at the top, with nothing of the last one open. */}
      {view === "rankings" ? (
        <RankingsView />
      ) : isIndex(symbol) ? (
        <EmptyState title="Nothing here for an index">
          The models and the technical reading are about stocks. Pick one to see them.
        </EmptyState>
      ) : (
        <StockView key={symbol} symbol={symbol} />
      )}
    </div>
  );
}

function Controls() {
  const [view, setView] = useView();
  const [horizon, setHorizon] = useHorizon();
  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-x-2 border-b px-1.5 py-0.5">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="AI view"
        value={view}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => {
          const next = VIEWS.find((id) => id === value);
          if (next) void setView(next);
        }}
      >
        {VIEWS.map((id) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {TITLES[id]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="flex items-center gap-1 text-xs text-muted-foreground">
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="How far ahead"
          value={String(horizon)}
          onValueChange={(value) => {
            const next = HORIZONS.find((item) => String(item) === value);
            if (next) void setHorizon(next);
          }}
        >
          {HORIZONS.map((item) => (
            <ToggleGroupItem
              key={item}
              value={String(item)}
              aria-label={sessionsText(item)}
              className="h-7 min-w-7 px-1.5 text-xs text-muted-foreground"
            >
              {item}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <span aria-hidden>sessions ahead</span>
      </div>
    </div>
  );
}
