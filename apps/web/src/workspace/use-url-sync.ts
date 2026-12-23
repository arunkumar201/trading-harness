import { useQueryStates, type inferParserType } from "nuqs";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { useInstruments } from "@/api/queries";

import { tabFor, useIntents, usePreferences } from "./preferences";
import { PANEL_PARAM, VIEW_PARAMS } from "./url-params";

const PARAMS = { ...VIEW_PARAMS, panel: PANEL_PARAM };
type View = inferParserType<typeof VIEW_PARAMS>;

/** These are places to go back to. The rest are settings, which replace the entry in the history. */
const STEPS = ["symbol", "left", "dock"] as const satisfies readonly (keyof View)[];

/** What the stores show now, in the address's words. */
function currentView(): View {
  const { symbol, timeframe, leftTab, dockTab } = usePreferences.getState();
  const { backtestId, researchId } = useIntents.getState();
  // The browser may keep a value from another version. The address must not get one that it refuses.
  return {
    symbol: VIEW_PARAMS.symbol.parse(symbol),
    interval: VIEW_PARAMS.interval.parse(timeframe),
    left: VIEW_PARAMS.left.parse(leftTab),
    dock: VIEW_PARAMS.dock.parse(dockTab),
    backtest: backtestId && VIEW_PARAMS.backtest.parse(backtestId),
    research: researchId && VIEW_PARAMS.research.parse(researchId),
  };
}

/** The values of `now` that differ from `before`. */
function changes(now: View, before: View): Partial<View> {
  return Object.fromEntries(
    Object.entries(now).filter(([key, value]) => value !== before[key as keyof View]),
  );
}

/** Puts the address's view in the stores. What it lacks stays as this browser remembers it. */
function show(view: View, symbols: readonly string[]): void {
  const { symbol, interval, left, dock, backtest, research } = view;
  usePreferences.setState({
    ...(symbol && symbols.includes(symbol) && { symbol }),
    ...(interval && { timeframe: interval }),
    ...(left && { leftTab: left }),
    ...(dock && { dockTab: dock }),
  });
  const { backtestId, researchId } = useIntents.getState();
  if (backtest !== backtestId || research !== researchId) {
    useIntents.setState({ backtestId: backtest, researchId: research });
  }
  usePreferences.getState().fitToMarket(symbols);
}

/**
 * Keeps the address and the stores the same. The address wins when the page opens and on Back and
 * Forward, and any other change of a store is written to it. Every entry in the history holds the
 * whole view, so a link shows the same in a browser that remembers something else.
 *
 * Answers whether the stores have the address's view yet. Draw no panel before that, or it would
 * first ask the backend for another stock.
 */
export function useUrlSync(wide: boolean): boolean {
  const { data } = useInstruments();
  const [{ panel, ...view }, setUrl] = useQueryStates(PARAMS);
  const { symbol, interval, left, dock, backtest, research } = view;
  const [ready, setReady] = useState(false);
  const isShowing = useRef(false);

  useLayoutEffect(() => {
    const asked: View = { symbol, interval, left, dock, backtest, research };
    const symbols = data?.instruments.map((item) => item.symbol) ?? [];
    isShowing.current = true;
    show(asked, symbols);
    if (wide && panel) usePreferences.setState(tabFor(panel));
    isShowing.current = false;

    const fixes: Partial<View> & { panel?: null } = changes(currentView(), asked);
    // Until the list of stocks is there, nobody knows whether this one exists. So it stays.
    if (symbol && !symbols.length) delete fixes.symbol;
    // The two tabs say it all in a wide window. An old panel would undo them after a reload.
    if (wide && panel) fixes.panel = null;
    if (Object.keys(fixes).length) void setUrl(fixes, { history: "replace" });
    // Once, after the stores have changed. The panels must not be drawn before that.
    // oxlint-disable-next-line react/set-state-in-effect
    setReady(true);
  }, [symbol, interval, left, dock, backtest, research, panel, data, wide, setUrl]);

  useEffect(() => {
    let before = currentView();
    const write = () => {
      const now = currentView();
      const changed = changes(now, before);
      before = now;
      if (isShowing.current || !Object.keys(changed).length) return;
      const isStep = STEPS.some((key) => key in changed);
      void setUrl(changed, { history: isStep ? "push" : "replace" });
    };
    const stops = [usePreferences.subscribe(write), useIntents.subscribe(write)];
    return () => stops.forEach((stop) => stop());
  }, [setUrl]);

  return ready;
}
