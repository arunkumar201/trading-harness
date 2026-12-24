import { useInstruments } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { labelOf } from "@/lib/instrument";
import { useIntents, usePreferences } from "@/workspace/preferences";

import type { ToolCallView } from "./store";
import {
  isInAiView,
  resultBacktestId,
  resultDraft,
  resultProposal,
  resultResearchId,
  resultSymbol,
} from "./tool-info";

const unique = (items: (string | null)[]): string[] => [
  ...new Set(items.filter((item) => item !== null)),
];

const strategyOf = (tools: readonly ToolCallView[], id: string): string | null => {
  const strategy = tools.find((tool) => resultBacktestId(tool) === id)?.arguments["strategy"];
  return typeof strategy === "string" ? strategy.replaceAll("_", " ") : null;
};

/** Where to go on in the workspace with what this answer is about. Each place once. */
export function AnswerActions({ tools }: { tools: readonly ToolCallView[] }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  const { openBacktest, openResearch, openPanel } = useIntents();
  const instruments = useInstruments().data?.instruments;
  // A chart of a symbol the backend doesn't know would only show an error.
  const isKnown = (symbol: string) =>
    !instruments || instruments.some((instrument) => instrument.symbol === symbol);
  // A card that waits for a press has buttons enough.
  if (tools.some((tool) => resultDraft(tool) || resultProposal(tool))) return null;

  const stocks = unique(tools.map(resultSymbol)).filter(isKnown);
  const inAiView = unique(tools.filter(({ name }) => isInAiView(name)).map(resultSymbol)).filter(
    isKnown,
  );
  const backtests = unique(tools.map(resultBacktestId));
  const research = unique(tools.map(resultResearchId));
  if (!stocks.length && !backtests.length && !research.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {stocks.map((symbol) => (
        <Button key={symbol} size="xs" variant="outline" onClick={() => setSymbol(symbol)}>
          Open chart <Of names={stocks} name={labelOf(symbol)} />
        </Button>
      ))}
      {inAiView.length === 1 &&
        inAiView.map((symbol) => (
          <Button
            key={symbol}
            size="xs"
            variant="outline"
            onClick={() => {
              setSymbol(symbol);
              openPanel("predictions");
            }}
          >
            Open AI view <span className="sr-only">of {labelOf(symbol)}</span>
          </Button>
        ))}
      {backtests.map((id, index) => (
        <Button key={id} size="xs" variant="outline" onClick={() => openBacktest(id)}>
          Open backtest{backtests.length > 1 && <> of {strategyOf(tools, id) ?? index + 1}</>}
        </Button>
      ))}
      {research.map((id) => (
        <Button key={id} size="xs" variant="outline" onClick={() => openResearch(id)}>
          Open research
        </Button>
      ))}
    </div>
  );
}

/** Which one, said on the screen only where there are several. */
const Of = ({ names, name }: { names: readonly string[]; name: string }) => (
  <span className={names.length > 1 ? undefined : "sr-only"}>of {name}</span>
);
