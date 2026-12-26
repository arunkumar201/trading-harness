import { useQueryState, useQueryStates, type inferParserType } from "nuqs";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { useInstruments } from "@/api/queries";
import { PORTFOLIO_PARAM } from "@/features/trading/url-params";
import { countryOf, isIndian } from "@/lib/instrument";
import { isWorkspacePath } from "@/lib/route";

import { placeOf, shareOf, tabFor, useIntents, usePreferences } from "./preferences";
import { hiddenSections, hideExactly, SECTIONS } from "./sections";
import { PANEL_PARAM, VIEW_PARAMS } from "./url-params";
import { useUnpriced } from "./use-unpriced";

const PARAMS = { ...VIEW_PARAMS, panel: PANEL_PARAM };
type View = inferParserType<typeof VIEW_PARAMS>;

/** These are places to go back to. The rest are settings, which replace the entry in the history. */
const STEPS = ["symbol", "left", "dock", "right"] as const satisfies readonly (keyof View)[];

/** What the stores show now, in the address's words. */
function currentView(): View {
  const { symbol, timeframe, leftTab, dockTab, rightTab, sections, openList } =
    usePreferences.getState();
  const { backtestId, researchId } = useIntents.getState();
  // The browser may keep a value from another version. The address must not get one that it refuses.
  return {
    symbol: VIEW_PARAMS.symbol.parse(symbol),
    market: isIndian(symbol) ? null : countryOf(symbol),
    interval: VIEW_PARAMS.interval.parse(timeframe),
    left: VIEW_PARAMS.left.parse(leftTab),
    dock: VIEW_PARAMS.dock.parse(dockTab),
    right: VIEW_PARAMS.right.parse(rightTab),
    hide: hiddenSections(sections).join(",") || null,
    list: openList || null,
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
function show(view: View, priced: readonly string[], listed: readonly string[]): void {
  const { market, interval, left, dock, right, hide, list, backtest, research } = view;
  const hidden = hide?.split(",");
  const isThere = view.symbol && (priced.includes(view.symbol) || listed.includes(view.symbol));
  // The stock says which market it is of, so the market alone counts only without one.
  const isElsewhere = market && countryOf(usePreferences.getState().symbol) !== market;
  const symbol = isThere ? view.symbol : isElsewhere && shareOf(market, priced);
  usePreferences.setState({
    ...(symbol && { symbol }),
    ...(interval && { timeframe: interval }),
    ...(left && { leftTab: left }),
    ...(dock && { dockTab: "positions", ...tabFor(placeOf(dock).panel) }),
    ...(right && { rightTab: right }),
    ...(list && { openList: list }),
  });
  if (hidden) {
    // Not `arrange`: following a link is no wish to have it so on every computer.
    usePreferences.setState(({ sections }) => ({
      sections: hideExactly(
        sections,
        SECTIONS.filter((id) => hidden.includes(id)),
      ),
    }));
  }
  const { backtestId, researchId } = useIntents.getState();
  if (backtest !== backtestId || research !== researchId) {
    useIntents.setState({ backtestId: backtest, researchId: research });
  }
  usePreferences.getState().fitToMarket(priced, listed);
}

/**
 * Whether the chosen stock, or every stock of the list that shows, has no price. A stock with a
 * price is shown at once, also while the list of every share is slow or out of reach.
 */
function needsLookup(asked: string | null, instruments: readonly { symbol: string }[] = []) {
  const { symbol, watchlist } = usePreferences.getState();
  const priced = new Set(instruments.map((item) => item.symbol));
  return (
    !priced.has(asked ?? symbol) || (!!watchlist.length && !watchlist.some((s) => priced.has(s)))
  );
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
  const [, setPortfolio] = useQueryState("portfolio", PORTFOLIO_PARAM);
  const { symbol, market, interval, left, dock, right, hide, list, backtest, research } = view;
  const [ready, setReady] = useState(false);
  const isShowing = useRef(false);
  // A share without a price is accepted too, once the list of every share has said it exists.
  const mine = usePreferences((state) =>
    [state.symbol, ...state.watchlist, ...state.watchlists.flatMap((item) => item.symbols)].join(),
  );
  const { found, waiting, failed } = useUnpriced(data?.instruments, [symbol, ...mine.split(",")]);

  useLayoutEffect(() => {
    // Nothing moves until the lookup has answered, when it decides what is shown.
    if (waiting && needsLookup(symbol, data?.instruments)) return;
    const asked: View = {
      symbol,
      market,
      interval,
      left,
      dock,
      right,
      hide,
      list,
      backtest,
      research,
    };
    const priced = data?.instruments.map((item) => item.symbol) ?? [];
    const listed = found?.listings.map((item) => item.symbol) ?? [];
    if (failed) {
      // Nobody may be moved, and no list replaced, because the lookup told nothing.
      const { symbol: chosen, watchlist } = usePreferences.getState();
      listed.push(chosen, ...watchlist, ...(symbol ? [symbol] : []));
    }
    const invented = found?.invented ?? [];
    isShowing.current = true;
    if (invented.length) usePreferences.getState().dropInvented(invented);
    show(asked, priced, listed);
    if (wide && panel) usePreferences.setState(tabFor(placeOf(panel).panel));
    isShowing.current = false;

    const fixes: Partial<View> & { panel?: "positions" | null } = changes(currentView(), asked);
    // The parser drops sections that don't exist, so the address can still name one.
    const written = new URLSearchParams(window.location.search).get("hide");
    if (!("hide" in fixes) && written !== hide) fixes.hide = hide;
    // Until the list of stocks is there, nobody knows whether this one exists. So it stays.
    const isKnown = priced.length + listed.length > 0;
    if ((symbol || market) && !isKnown && !invented.includes(symbol ?? "")) {
      delete fixes.symbol;
      delete fixes.market;
    }
    // The two tabs say it all in a wide window. An old panel would undo them after a reload.
    if (wide && panel) fixes.panel = null;
    // A panel that is a view of Positions now.
    const inPositions = (panel && placeOf(panel).portfolio) ?? (dock && placeOf(dock).portfolio);
    if (!wide && panel && placeOf(panel).portfolio) fixes.panel = "positions";
    if (inPositions) void setPortfolio(inPositions, { history: "replace" });
    if (Object.keys(fixes).length) void setUrl(fixes, { history: "replace" });
    // Once, after the stores have changed. The panels must not be drawn before that.
    // oxlint-disable-next-line react/set-state-in-effect
    setReady(true);
  }, [
    symbol,
    market,
    interval,
    left,
    dock,
    right,
    hide,
    list,
    backtest,
    research,
    panel,
    data,
    found,
    waiting,
    failed,
    wide,
    setUrl,
    setPortfolio,
  ]);

  useEffect(() => {
    let before = currentView();
    const write = () => {
      const now = currentView();
      const changed = changes(now, before);
      before = now;
      if (isShowing.current || !Object.keys(changed).length) return;
      // A sign-out resets the stores after the address has moved to the sign-in.
      if (!isWorkspacePath(window.location.pathname)) return;
      const isStep = STEPS.some((key) => key in changed);
      void setUrl(changed, { history: isStep ? "push" : "replace" });
    };
    const stops = [usePreferences.subscribe(write), useIntents.subscribe(write)];
    return () => stops.forEach((stop) => stop());
  }, [setUrl]);

  useEffect(
    () =>
      useIntents.subscribe(({ portfolio: now }, { portfolio: before }) => {
        if (now && now !== before) void setPortfolio(now.view);
      }),
    [setPortfolio],
  );

  return ready;
}
