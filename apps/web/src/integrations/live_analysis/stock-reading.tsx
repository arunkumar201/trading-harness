import { useAnalysisEvents, useLiveAnalysis } from "@/api/analysis-queries";
import { ActionBar } from "@/features/predictions/action-bar";
import { ReadingSection } from "@/features/predictions/reading-section";
import { labelOf } from "@/lib/instrument";

/** The whole reading of the selected stock, and what to do with it. */
export function StockReading({ symbol }: { symbol: string }) {
  const analysis = useLiveAnalysis(symbol);
  const events = useAnalysisEvents(symbol);
  return (
    <>
      <div
        // Scrolls, so the keyboard must be able to reach it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label={`Technical reading of ${labelOf(symbol)}`}
        className="min-h-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <ReadingSection
          query={analysis}
          events={events}
          sample={analysis.data?.data.analysis.synthetic ?? false}
        />
      </div>
      <ActionBar symbol={symbol} />
    </>
  );
}
