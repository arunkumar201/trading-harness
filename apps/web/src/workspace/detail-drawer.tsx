import {
  ActivityIcon,
  AlertTriangleIcon,
  ArrowUpRightIcon,
  BellIcon,
  BookmarkCheckIcon,
  BookmarkPlusIcon,
  CandlestickChartIcon,
  CircleHelpIcon,
  FlaskConicalIcon,
  LandmarkIcon,
  MicroscopeIcon,
  ReceiptTextIcon,
  SparklesIcon,
} from "lucide-react";
import { useQueryState } from "nuqs";
import type { ReactNode } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import {
  isActive as isBacktestActive,
  useAccount,
  useBacktest,
  useBacktestJobs,
  useBrokerPortfolio,
  useBrokers,
  useCancelOrder,
  useForecasts,
  useInstruments,
  useOrderHistory,
  useRegime,
} from "@/api/queries";
import { useResearchReport, useResearchRuns } from "@/api/research-queries";
import { useRefusal } from "@/api/roles";
import { useAlertNotifications, useHasServerAlerts, useServerAlerts } from "@/api/tool-queries";
import type { Broker, OrderView, ServerAlert } from "@/api/types";
import { MoneyPair } from "@/components/money-pair";
import {
  CloseNote,
  LiveChange,
  LiveChangePct,
  LivePrice,
  PriceMarks,
} from "@/components/live-price";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SymbolName } from "@/components/symbol-name";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { useAlerts } from "@/features/alerts/alert-store";
import { ruleText } from "@/features/alerts/conditions";
import { TOPICS } from "@/features/help/topics";
import { StageBadge } from "@/features/predictions/experimental-switch";
import { StockTimeline } from "@/features/timeline/stock-timeline";
import { zoneTitle } from "@/lib/display";
import {
  formatDate,
  formatDateTime,
  formatIn,
  formatInr,
  formatInrWhole,
  formatMoney,
  formatPercent,
  formatPrice,
  formatPriceIn,
  formatQuantity,
  formatUnits,
  toneClass,
} from "@/lib/format";
import { exchangeOf, isIndian, labelOf } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { rateOf } from "@/lib/purse";
import {
  canCancel,
  orderName,
  outcomeText,
  sessionText,
  SIDE_WORD,
  statusWord,
} from "@/lib/order-words";
import { navigate, usePath } from "@/lib/route";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";

import { openDrawer, useDetailDrawer, useDrawerCommandSync, type DrawerKind } from "./drawer-store";
import { focusPanel } from "./focus-panel";
import { placeOf, useIntents, usePreferences, watchedIn, type AnyPanel } from "./preferences";

const isWorkspacePath = (path: string) =>
  path === "/" || path === "/workspace" || path.startsWith("/workspace/");

const DRAWER_META: Record<DrawerKind, { title: string; subtitle: string }> = {
  symbol: { title: "Instrument snapshot", subtitle: "Live quote, signals, and quick actions" },
  order: { title: "Order lifecycle", subtitle: "Execution details, charges, and controls" },
  backtest: { title: "Backtest summary", subtitle: "Performance metrics and risk warnings" },
  research: { title: "Research brief", subtitle: "Claims, evidence, and points to weigh" },
  broker: { title: "Broker account", subtitle: "Connected holdings and cash balances" },
  alert: { title: "Alert details", subtitle: "Trigger rule and recent notifications" },
  help: { title: "Quick guide", subtitle: "Steps and workspace tips" },
};

/** Global contextual right-hand side drawer synced with `?drawer=<kind>&drawer_id=<id>`. */
export function DetailDrawer() {
  useDrawerCommandSync();
  const { isOpen, kind, id, closeDrawer } = useDetailDrawer();
  const path = usePath();
  const [, setView] = useQueryState("view");

  const goToWorkspacePanel = (panel: AnyPanel) => {
    useIntents.getState().openPanel(panel);
    if (isWorkspacePath(path)) {
      void setView(null);
      focusPanel(placeOf(panel).panel);
    } else {
      navigate(`/workspace?panel=${panel}`);
    }
    closeDrawer();
  };

  const meta = kind ? DRAWER_META[kind] : null;

  return (
    <Sheet open={isOpen} onOpenChange={(next) => !next && closeDrawer()}>
      <SheetContent side="right" className="w-full gap-0 p-0 sm:max-w-md md:max-w-lg">
        <SheetHeader className="border-b px-5 py-4 pr-11">
          <SheetTitle className="flex items-center gap-2 text-base">
            {kind === "symbol" && id ? <SymbolName symbol={id} /> : (meta?.title ?? "Details")}
          </SheetTitle>
          <SheetDescription className="text-xs">
            {meta?.subtitle ?? "Contextual information"}
          </SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {isOpen && kind && id && (
            <>
              {kind === "symbol" && (
                <SymbolDetail symbol={id} onOpenPanel={goToWorkspacePanel} onClose={closeDrawer} />
              )}
              {kind === "order" && (
                <OrderDetail orderId={id} onOpenPanel={goToWorkspacePanel} onClose={closeDrawer} />
              )}
              {kind === "backtest" && (
                <BacktestDetail runId={id} onOpenPanel={goToWorkspacePanel} onClose={closeDrawer} />
              )}
              {kind === "research" && (
                <ResearchDetail runId={id} onOpenPanel={goToWorkspacePanel} onClose={closeDrawer} />
              )}
              {kind === "broker" && <BrokerDetail brokerId={id} onClose={closeDrawer} />}
              {kind === "alert" && (
                <AlertDetail alertId={id} onOpenPanel={goToWorkspacePanel} onClose={closeDrawer} />
              )}
              {kind === "help" && <HelpDetail topicId={id} onClose={closeDrawer} />}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-2">
      <h3 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
        {title}
      </h3>
      {children}
    </section>
  );
}

function StatRow({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1 text-xs">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className={cn("font-mono font-medium tabular-nums", tone)}>{value}</dd>
    </div>
  );
}

function SymbolDetail({
  symbol,
  onOpenPanel,
  onClose,
}: {
  symbol: string;
  onOpenPanel: (panel: AnyPanel) => void;
  onClose: () => void;
}) {
  useWatchSymbols([symbol]);
  const instruments = useInstruments().data?.instruments;
  const info = instruments?.find((item) => item.symbol === symbol);
  const regime = useRegime().data;
  const forecasts = useForecasts(symbol, 5).data;
  const account = useAccount().data;
  const watched = usePreferences((state) => watchedIn(state).includes(symbol));
  const addToWatchlist = usePreferences((state) => state.addToWatchlist);
  const removeFromWatchlist = usePreferences((state) => state.removeFromWatchlist);
  const setSymbol = usePreferences((state) => state.setSymbol);
  const tradeRefusal = useRefusal("trader", "Placing orders");

  const position = account?.positions.find((pos) => pos.symbol === symbol);
  const recentOrders = (account?.orders ?? []).filter((o) => o.symbol === symbol).slice(0, 4);
  const topForecast = forecasts?.forecasts[0];
  // A model that nobody knows must not pass for one in use.
  const stage =
    forecasts?.models.find(({ id }) => id === topForecast?.model_id)?.stage ?? "candidate";

  const triggerOrder = (side: "BUY" | "SELL") => {
    useIntents.getState().openTicket({ symbol, side });
    onOpenPanel("trade");
  };

  return (
    <div className="grid gap-5">
      <div className="rounded-lg border bg-muted/30 p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-foreground">{info?.name ?? labelOf(symbol)}</p>
            <p className="text-xs text-muted-foreground">
              {exchangeOf(symbol)}
              {info?.sector ? ` · ${info.sector}` : ""}
              {info?.isin ? ` · ${info.isin}` : ""}
            </p>
          </div>
          {forecasts?.synthetic && <SampleBadge label="Sample" />}
        </div>
        <div className="mt-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="font-mono text-2xl font-semibold tracking-tight tabular-nums">
            <LivePrice symbol={symbol} />
          </span>
          <span className="font-mono text-xs font-medium tabular-nums">
            <LiveChange symbol={symbol} /> (<LiveChangePct symbol={symbol} />)
          </span>
          <PriceMarks symbol={symbol} />
        </div>
        <CloseNote symbol={symbol} className="mt-1 block" />
      </div>

      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          disabled={tradeRefusal !== null}
          title={tradeRefusal ?? undefined}
          onClick={() => triggerOrder("BUY")}
        >
          Buy {labelOf(symbol)}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={tradeRefusal !== null}
          title={tradeRefusal ?? undefined}
          onClick={() => triggerOrder("SELL")}
        >
          Sell {labelOf(symbol)}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            setSymbol(symbol);
            onOpenPanel("chart");
          }}
        >
          <CandlestickChartIcon aria-hidden /> Open Chart
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => (watched ? removeFromWatchlist(symbol) : addToWatchlist(symbol))}
        >
          {watched ? (
            <>
              <BookmarkCheckIcon aria-hidden /> Watched
            </>
          ) : (
            <>
              <BookmarkPlusIcon aria-hidden /> Watch
            </>
          )}
        </Button>
      </div>
      {tradeRefusal && <p className="text-xs text-muted-foreground">{tradeRefusal}</p>}

      <Separator />

      <Section title="Regime & 5-session forecast">
        <dl className="divide-y rounded-lg border px-3 py-1">
          {/* It is worked out from Indian shares, and says nothing about others. */}
          {isIndian(symbol) && (
            <StatRow
              label="Market regime"
              value={regime ? `${regime.state} (${formatPercent(regime.trend_pct)})` : "Loading…"}
            />
          )}
          {topForecast ? (
            <>
              <StatRow
                label="Gain probability"
                value={
                  <span className="inline-flex items-center gap-1.5">
                    <StageBadge stage={stage} />
                    {formatPercent(topForecast.probability * 100, { signed: false })}
                  </span>
                }
              />
              <StatRow
                label="Net expected return"
                value={formatPercent(topForecast.net_expected_return * 100)}
                tone={toneClass(topForecast.net_expected_return)}
              />
            </>
          ) : (
            <StatRow
              label="Model forecast"
              value={forecasts?.without[0]?.reason ?? "No active forecast"}
            />
          )}
        </dl>
        <Button
          variant="link"
          size="xs"
          className="justify-start px-0"
          onClick={() => {
            setSymbol(symbol);
            onOpenPanel("predictions");
          }}
        >
          <SparklesIcon aria-hidden /> View full AI view <ArrowUpRightIcon aria-hidden />
        </Button>
      </Section>

      {isIndian(symbol) && (
        <Section title="What happened">
          <StockTimeline symbol={symbol} />
        </Section>
      )}

      {position && (
        <Section title="Paper position">
          <dl className="divide-y rounded-lg border px-3 py-1">
            <StatRow label="Quantity" value={formatQuantity(position.quantity)} />
            <StatRow
              label="Average price"
              value={formatMoney(position.average_price, position.currency)}
            />
            <StatRow
              label="Market value"
              value={
                <MoneyPair
                  value={position.market_value}
                  currency={position.currency}
                  rate={account && rateOf(account, position.currency)}
                />
              }
            />
            <StatRow
              label="Unrealised P&L"
              value={formatMoney(position.unrealised_pnl, position.currency)}
              tone={toneClass(toNumber(position.unrealised_pnl))}
            />
          </dl>
        </Section>
      )}

      <Section title="Recent paper orders">
        {recentOrders.length ? (
          <ul className="divide-y rounded-lg border">
            {recentOrders.map((order) => (
              <li key={order.id}>
                <button
                  type="button"
                  onClick={() => openDrawer("order", order.id)}
                  className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs hover:bg-accent"
                >
                  <span className="font-medium">{orderName(order)}</span>
                  <span className="text-muted-foreground">{statusWord(order)}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No paper orders for {labelOf(symbol)}.</p>
        )}
        <Button
          variant="link"
          size="xs"
          className="justify-start px-0"
          onClick={() => {
            onClose();
            onOpenPanel("orders");
          }}
        >
          <ReceiptTextIcon aria-hidden /> Open Orders panel <ArrowUpRightIcon aria-hidden />
        </Button>
      </Section>
    </div>
  );
}

function OrderDetail({
  orderId,
  onOpenPanel,
  onClose,
}: {
  orderId: string;
  onOpenPanel: (panel: AnyPanel) => void;
  onClose: () => void;
}) {
  const { data: account, isLoading: accountLoading } = useAccount();
  const history = useOrderHistory();
  const cancel = useCancelOrder();
  const refusal = useRefusal("trader", "Cancelling orders");

  const order: OrderView | undefined =
    account?.orders.find((o) => o.id === orderId) ??
    history.data?.pages.flatMap((page) => page.orders).find((o) => o.id === orderId);

  if (!order) {
    if (accountLoading || history.isLoading) return <LoadingState label="Loading order" />;
    return (
      <Alert>
        <AlertTriangleIcon aria-hidden />
        <AlertTitle>Order not found</AlertTitle>
        <AlertDescription>
          Order <code>{orderId}</code> is not in recent or loaded history.
        </AlertDescription>
      </Alert>
    );
  }

  const handleCancel = async () => {
    try {
      await cancel.mutateAsync(order.id);
      toast(`Cancelled ${orderName(order)}`);
    } catch (error) {
      toast.error(`Could not cancel ${orderName(order)}`, { description: errorMessage(error) });
    }
  };

  const handleOpenTicket = () => {
    useIntents.getState().openTicket({
      symbol: order.symbol,
      side: order.side,
      type: order.order_type,
      quantity: order.quantity,
      ...(order.price !== null && { price: toNumber(order.price) }),
      ...(order.trigger_price !== null && { trigger: toNumber(order.trigger_price) }),
    });
    onOpenPanel("trade");
  };

  return (
    <div className="grid gap-5">
      <div className="flex items-start justify-between gap-3 rounded-lg border bg-muted/30 p-4">
        <div className="grid gap-1">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold">{orderName(order)}</span>
            <Badge variant={order.status === "REJECTED" ? "destructive" : "secondary"}>
              {statusWord(order)}
            </Badge>
          </div>
          <p className="text-xs text-muted-foreground">{outcomeText(order)}</p>
        </div>
      </div>

      <dl className="divide-y rounded-lg border px-3 py-1">
        <StatRow label="Side" value={SIDE_WORD[order.side]} />
        <StatRow label="Order type" value={order.order_type} />
        <StatRow
          label="Quantity"
          value={`${formatQuantity(order.filled_quantity)} / ${formatQuantity(order.quantity)}`}
        />
        <StatRow label="Limit price" value={formatPriceIn(order.currency, order.price)} />
        <StatRow label="Trigger price" value={formatPriceIn(order.currency, order.trigger_price)} />
        <StatRow label="Average fill" value={formatMoney(order.average_price, order.currency)} />
        <StatRow label="Charges" value={formatMoney(order.charges, order.currency)} />
        <StatRow label={`Placed (${zoneTitle()})`} value={formatDateTime(order.placed_at)} />
        <StatRow label={`Filled (${zoneTitle()})`} value={formatDateTime(order.filled_at)} />
        <StatRow label="Session" value={sessionText(order) ?? "–"} />
      </dl>

      {order.reason && (
        <Alert variant={order.status === "REJECTED" ? "destructive" : "default"}>
          <AlertTitle>Venue / limit note</AlertTitle>
          <AlertDescription>{order.reason}</AlertDescription>
        </Alert>
      )}

      <div className="flex flex-wrap gap-2">
        {canCancel(order) && !refusal && (
          <Button
            size="sm"
            variant="destructive"
            disabled={cancel.isPending}
            onClick={() => void handleCancel()}
          >
            {cancel.isPending ? "Cancelling…" : "Cancel order"}
          </Button>
        )}
        <Button size="sm" variant="outline" onClick={handleOpenTicket}>
          Fill in ticket
        </Button>
        <Button size="sm" variant="ghost" onClick={() => openDrawer("symbol", order.symbol)}>
          View {labelOf(order.symbol)}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            onClose();
            onOpenPanel("orders");
          }}
        >
          Orders tab
        </Button>
      </div>
    </div>
  );
}

const WARNINGS_SHOWN = 4;

function BacktestDetail({
  runId,
  onOpenPanel,
}: {
  runId: string;
  onOpenPanel: (panel: AnyPanel) => void;
  onClose: () => void;
}) {
  const jobs = useBacktestJobs();
  const job = jobs.data?.find((item) => item.id === runId);
  const { data: run, error, refetch } = useBacktest(job && isBacktestActive(job) ? null : runId);

  if (job && isBacktestActive(job)) {
    return (
      <div className="grid gap-3">
        <Badge variant="secondary">{job.state}</Badge>
        <p className="text-xs text-muted-foreground">
          Strategy: <span className="font-medium text-foreground">{job.strategy}</span> (
          {job.progress.done} / {job.progress.total} sessions)
        </p>
        <Button
          size="sm"
          onClick={() => {
            useIntents.getState().openBacktest(runId);
            onOpenPanel("backtests");
          }}
        >
          <FlaskConicalIcon aria-hidden /> Open Backtests panel
        </Button>
      </div>
    );
  }

  if (!run) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading backtest" />;
  }

  const { report } = run;
  const { spec, metrics, warnings, meta, equity } = report;
  // The request may name no days. The curve has those that the run covered.
  const [start, end] = [equity[0]?.date ?? spec.start, equity.at(-1)?.date ?? spec.end];

  return (
    <div className="grid gap-5">
      <div className="flex items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold capitalize">{spec.strategy.replace("_", " ")}</p>
          <p className="text-xs text-muted-foreground">
            {start && end ? `${formatDate(start)} – ${formatDate(end)}` : "All days"} ·{" "}
            {spec.symbols?.length ?? "All"} symbols
          </p>
        </div>
        {meta.synthetic && <SampleBadge label="Sample" />}
      </div>

      <dl className="divide-y rounded-lg border px-3 py-1">
        <StatRow
          label="Net CAGR"
          value={formatPercent(metrics.net_cagr !== null ? metrics.net_cagr * 100 : null)}
          tone={toneClass(metrics.net_cagr)}
        />
        <StatRow
          label="Gross CAGR"
          value={formatPercent(metrics.gross_cagr !== null ? metrics.gross_cagr * 100 : null)}
        />
        <StatRow label="Net Sharpe" value={formatPrice(metrics.net_sharpe)} />
        <StatRow
          label="Max drawdown"
          value={formatPercent(
            metrics.net_max_drawdown !== null ? metrics.net_max_drawdown * 100 : null,
          )}
          tone="text-down"
        />
        <StatRow label="Final net value" value={formatInrWhole(metrics.final_net_value)} />
        <StatRow label="Total costs" value={formatInrWhole(metrics.total_cost_inr)} />
      </dl>

      {warnings.length > 0 && (
        <Alert>
          <AlertTriangleIcon aria-hidden />
          <AlertTitle>Warnings ({warnings.length})</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4 text-xs">
              {warnings.slice(0, WARNINGS_SHOWN).map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
            {warnings.length > WARNINGS_SHOWN && (
              <p className="text-xs">
                {warnings.length - WARNINGS_SHOWN} more in the full backtest.
              </p>
            )}
          </AlertDescription>
        </Alert>
      )}

      <Button
        size="sm"
        onClick={() => {
          useIntents.getState().openBacktest(runId);
          onOpenPanel("backtests");
        }}
      >
        <FlaskConicalIcon aria-hidden /> Open full backtest
      </Button>
    </div>
  );
}

function ResearchDetail({
  runId,
  onOpenPanel,
}: {
  runId: string;
  onOpenPanel: (panel: AnyPanel) => void;
  onClose: () => void;
}) {
  const runs = useResearchRuns();
  const summary = runs.data?.data.runs.find((item) => item.run_id === runId);
  const { data, error, refetch } = useResearchReport(runId);

  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading research" />;
  }

  const report = data.data.report;

  return (
    <div className="grid gap-5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-sm font-semibold">
            {report?.symbol ?? summary?.symbol ?? "Research run"}
          </p>
          <p className="text-xs text-muted-foreground">
            {report?.question ?? summary?.question ?? `Run ${runId}`}
          </p>
        </div>
        <Badge variant="secondary">{data.data.status}</Badge>
      </div>

      {report ? (
        <>
          {report.synthetic && <SampleBadge label="Sample research" />}
          {report.warnings.length > 0 && (
            <Alert>
              <AlertTriangleIcon aria-hidden />
              <AlertTitle>Notes</AlertTitle>
              <AlertDescription className="text-xs">{report.warnings.join(" ")}</AlertDescription>
            </Alert>
          )}
          {report.points_to_weigh.length > 0 && (
            <Section title="Points to weigh">
              <ul className="list-disc space-y-1 pl-4 text-xs text-muted-foreground">
                {report.points_to_weigh.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </Section>
          )}
          <Section title={`Claims (${report.claims.length})`}>
            <ul className="grid gap-2">
              {report.claims.slice(0, 6).map((claim) => (
                <li key={claim.text} className="rounded-lg border p-2.5 text-xs">
                  <div className="mb-1 flex items-center gap-1.5">
                    <Badge
                      variant={
                        claim.side === "for"
                          ? "up"
                          : claim.side === "against"
                            ? "down"
                            : "secondary"
                      }
                    >
                      {claim.side}
                    </Badge>
                    <span className="text-2xs text-muted-foreground capitalize">
                      {claim.confidence} confidence
                    </span>
                  </div>
                  <p>{claim.text}</p>
                </li>
              ))}
            </ul>
          </Section>
        </>
      ) : (
        <p className="text-xs text-muted-foreground">
          Status is {data.data.status}. Open the Research panel to follow progress.
        </p>
      )}

      <Button
        size="sm"
        onClick={() => {
          useIntents.getState().openResearch(runId);
          onOpenPanel("research");
        }}
      >
        <MicroscopeIcon aria-hidden /> Open full report
      </Button>
    </div>
  );
}

function BrokerDetail({ brokerId, onClose }: { brokerId: string; onClose: () => void }) {
  const { data: brokers, error, refetch } = useBrokers();
  const broker: Broker | undefined = brokers?.find((item) => item.id === brokerId);

  if (!brokers) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading broker" />;
  }

  if (!broker) {
    return (
      <Alert>
        <AlertTitle>Broker not found</AlertTitle>
        <AlertDescription>No broker matched id {brokerId}.</AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="grid gap-5">
      <div className="flex items-start justify-between gap-2 rounded-lg border bg-muted/30 p-4">
        <div>
          <p className="text-sm font-semibold">{broker.title}</p>
          <p className="text-xs text-muted-foreground">
            {broker.markets.join(", ")} · {broker.currencies.join(", ")}
          </p>
          {broker.account_label && (
            <p className="mt-1 text-xs font-medium">{broker.account_label}</p>
          )}
        </div>
        <Badge variant={broker.state === "connected" ? "up" : "secondary"}>{broker.state}</Badge>
      </div>

      {broker.sample && <SampleBadge label="Sample broker" />}
      {broker.notice && <p className="text-xs text-muted-foreground">{broker.notice}</p>}

      {broker.state === "connected" && <BrokerPortfolioSection brokerId={broker.id} />}

      <Button
        size="sm"
        variant="outline"
        onClick={() => {
          navigate("/account/brokers");
          onClose();
        }}
      >
        <LandmarkIcon aria-hidden /> Manage brokers
      </Button>
    </div>
  );
}

function BrokerPortfolioSection({ brokerId }: { brokerId: string }) {
  const { data, error, refetch } = useBrokerPortfolio(brokerId);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading broker holdings" />;
  }
  return (
    <div className="grid gap-4">
      <Section title="Cash balances">
        {data.cash.length ? (
          <dl className="divide-y rounded-lg border px-3 py-1">
            {data.cash.map((item) => (
              <StatRow
                key={item.currency}
                label={item.currency}
                value={formatIn(item.currency, item.amount)}
              />
            ))}
          </dl>
        ) : (
          <p className="text-xs text-muted-foreground">No cash balances reported.</p>
        )}
      </Section>
      <Section title={`Holdings (${data.holdings.length})`}>
        {data.holdings.length ? (
          <ul className="divide-y rounded-lg border">
            {data.holdings.slice(0, 8).map((holding) => (
              <li
                key={`${holding.market}-${holding.symbol}`}
                className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <p className="truncate font-medium">{holding.symbol}</p>
                  <p className="text-2xs text-muted-foreground">
                    {formatUnits(holding.quantity)} · {holding.market}
                  </p>
                </div>
                <div className="text-right font-mono tabular-nums">
                  <p>{formatIn(holding.currency, holding.value)}</p>
                  <p className={cn("text-2xs", toneClass(toNumber(holding.profit)))}>
                    {formatIn(holding.currency, holding.profit, { signed: true })}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No holdings at this broker.</p>
        )}
      </Section>
    </div>
  );
}

function describeAlertTrigger(alert: ServerAlert): string {
  const t = alert.trigger;
  switch (t.kind) {
    case "price_level":
      return `Price ${t.side} ${formatInr(t.level)}`;
    case "percent_move":
      return `Move ${t.direction} ${t.pct}%`;
    case "volume_jump":
      return `Volume ${t.multiple}× (${t.interval})`;
    case "indicator":
      return `${t.indicator} ${t.side} ${t.level ?? "signal"}`;
    case "event":
      return `News event (severity >= ${t.min_severity})`;
    case "stale_feed":
      return `Feed silent for ${t.seconds}s`;
    case "daily_loss":
      return `${t.pct_of_limit}% of daily loss limit`;
    case "forecast_change":
      return `Forecast turns or moves ${t.points} points`;
  }
}

function AlertDetail({
  alertId,
  onOpenPanel,
}: {
  alertId: string;
  onOpenPanel: (panel: AnyPanel) => void;
  onClose: () => void;
}) {
  const onServer = useHasServerAlerts().data === true;
  const serverAlerts = useServerAlerts();
  const notifications = useAlertNotifications(onServer);
  const localAlerts = useAlerts((state) => state.alerts);

  const serverAlert = serverAlerts.data?.data.alerts.find((item) => item.id === alertId);
  const localAlert = localAlerts.find((item) => item.id === alertId);

  if (!serverAlert && !localAlert) {
    if (onServer && serverAlerts.isLoading) return <LoadingState label="Loading alert" />;
    return (
      <Alert>
        <AlertTitle>Alert not found</AlertTitle>
        <AlertDescription>No alert matched id {alertId}.</AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="grid gap-5">
      {serverAlert ? (
        <>
          <div className="flex items-start justify-between gap-2 rounded-lg border bg-muted/30 p-4">
            <div>
              <p className="text-sm font-semibold">{serverAlert.name}</p>
              <p className="text-xs text-muted-foreground">{describeAlertTrigger(serverAlert)}</p>
            </div>
            <Badge variant="secondary">{serverAlert.status}</Badge>
          </div>
          <dl className="divide-y rounded-lg border px-3 py-1">
            <StatRow label="Instrument" value={serverAlert.instrument_id ?? "Workspace-wide"} />
            <StatRow label="Repeat" value={serverAlert.repeat} />
            <StatRow label="Created" value={formatDateTime(serverAlert.created_at)} />
          </dl>
          <Section title="Recent notifications">
            {notifications.data?.data.notifications.length ? (
              <ul className="divide-y rounded-lg border">
                {notifications.data.data.notifications.slice(0, 5).map((note) => (
                  <li key={note.id} className="grid gap-0.5 px-3 py-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">{note.title}</span>
                      <span className="text-2xs text-muted-foreground">
                        {formatDateTime(note.created_at)}
                      </span>
                    </div>
                    <p className="text-muted-foreground">{note.body}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted-foreground">No notifications yet.</p>
            )}
          </Section>
        </>
      ) : localAlert ? (
        <div className="grid gap-3 rounded-lg border bg-muted/30 p-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold">{labelOf(localAlert.symbol)}</span>
            <Badge variant="secondary">{localAlert.triggered ? "Triggered" : "Waiting"}</Badge>
          </div>
          <p className="text-muted-foreground">{ruleText(localAlert)}</p>
        </div>
      ) : null}

      <Button size="sm" onClick={() => onOpenPanel("alerts")}>
        <BellIcon aria-hidden /> Open Alerts panel
      </Button>
    </div>
  );
}

function HelpDetail({ topicId, onClose }: { topicId: string; onClose: () => void }) {
  const topic = TOPICS.find((item) => item.id === topicId);
  const roleRefusal = useRefusal(topic?.role ?? "viewer", topic?.title ?? "This action");

  if (!topic) {
    return (
      <Alert>
        <AlertTitle>Topic not found</AlertTitle>
        <AlertDescription>No help topic matched {topicId}.</AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="grid gap-5">
      <div>
        <h3 className="text-sm font-semibold">{topic.title}</h3>
        <p className="mt-1 text-xs text-muted-foreground">{topic.lead}</p>
      </div>

      {topic.steps && topic.steps.length > 0 && (
        <Section title="Steps">
          <ol className="list-decimal space-y-1.5 pl-4 text-xs">
            {topic.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </Section>
      )}

      {topic.good.length > 0 && (
        <Section title="Good to know">
          <ul className="list-disc space-y-1.5 pl-4 text-xs text-muted-foreground">
            {topic.good.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </Section>
      )}

      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            navigate(`/help/${topic.id}`);
            onClose();
          }}
        >
          <CircleHelpIcon aria-hidden /> Full help page
        </Button>
        {topic.open && !roleRefusal && (
          <Button
            size="sm"
            onClick={() => {
              navigate(topic.open?.to ?? "/");
              onClose();
            }}
          >
            <ActivityIcon aria-hidden /> {topic.open.title}
          </Button>
        )}
      </div>
      {topic.role && roleRefusal && <p className="text-xs text-muted-foreground">{roleRefusal}</p>}
    </div>
  );
}
