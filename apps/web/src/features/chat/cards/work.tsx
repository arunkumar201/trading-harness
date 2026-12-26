import { useId, useState } from "react";

import { errorMessage } from "@/api/client";
import {
  isActive,
  isHeadline,
  useCancelResearch,
  useResearchReport,
  useResearchRefusal,
  useStartResearch,
} from "@/api/research-queries";
import { useCreateGoal } from "@/api/goal-queries";
import { useRefusal } from "@/api/roles";
import type {
  AccountBalance,
  AccountSnapshot,
  BacktestMetrics,
  BacktestReport,
  ExchangeRate,
  ResearchPlan,
  ResearchReport,
  ResearchRun,
  ResearchSide,
  ResearchStatus,
  ServerAlert,
} from "@/api/types";
import { MoneyPair, WholeAccount } from "@/components/money-pair";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { scheduleText } from "@/features/goals/words";
import { triggerText } from "@/lib/alert-trigger";
import {
  currencyName,
  formatDateTime,
  formatInr,
  formatMoney,
  formatPercent,
  formatPrice,
  formatPriceIn,
  formatQuantity,
  toneClass,
  withPlainDates,
} from "@/lib/format";
import { indiaDay } from "@/lib/india-day";
import { labelOf, toKey } from "@/lib/instrument";
import { toNumber } from "@/lib/money";
import { isWaiting, orderName, statusWord } from "@/lib/order-words";
import { rateOf } from "@/lib/purse";
import { cn } from "@/lib/utils";

import { answerProposal, useProposals } from "../proposal";
import { Change, type Column, Note, Stats, Table } from "./parts";
import type { measures } from "./shapes";

const inPercent = (fraction: number | null): number | null =>
  fraction === null ? null : fraction * 100;

export function BacktestView({
  metrics,
  report,
}: {
  metrics: BacktestMetrics;
  report: BacktestReport | null;
}) {
  const start = report?.spec.initial_capital;
  const end = report?.equity.at(-1);
  const benchmark = start && end ? (end.benchmark / start - 1) * 100 : null;
  const whole = start && end ? (end.net / start - 1) * 100 : null;
  return (
    <>
      {report && report.engine !== "paper" && (
        <p className="border-b px-3 py-2 text-xs text-muted-foreground">
          <strong className="font-medium text-foreground">Quick estimate, no risk limits.</strong>{" "}
          The Backtests panel applies the limits of the paper account, so its return differs.
        </p>
      )}
      <Stats
        items={[
          ["Return after costs", <Change key="whole" value={whole} />],
          ["Holding every stock equally", <Change key="benchmark" value={benchmark} />],
          ["A year, after costs", <Change key="cagr" value={inPercent(metrics.net_cagr)} />],
          ["Deepest fall", formatPercent(inPercent(metrics.net_max_drawdown))],
          ["Sharpe ratio", formatPrice(metrics.net_sharpe)],
          ["Costs", formatInr(metrics.total_cost_inr)],
        ]}
      />
      {report && report.warnings.length > 0 && <Note>{report.warnings.join(" ")}</Note>}
    </>
  );
}

const POSITIONS: readonly Column<AccountSnapshot["positions"][number]>[] = [
  {
    head: "Stock",
    cell: ({ symbol }) => <SymbolName symbol={symbol} className="font-medium" />,
  },
  { head: "Shares", cell: ({ quantity }) => formatQuantity(quantity), isNumber: true },
  {
    head: "Average",
    cell: (row) => formatPriceIn(row.currency, row.average_price),
    isNumber: true,
  },
  { head: "Value", cell: (row) => formatMoney(row.market_value, row.currency), isNumber: true },
  {
    head: "Profit or loss",
    cell: ({ unrealised_pnl, currency }) => (
      <span className={toneClass(toNumber(unrealised_pnl))}>
        {formatMoney(unrealised_pnl, currency, { signed: true })}
      </span>
    ),
    isNumber: true,
  },
];

/** What there is in one currency. */
function BalanceStats({
  balance,
  currency,
  rate,
}: {
  balance: Omit<AccountBalance, "currency">;
  currency: string;
  rate: ExchangeRate | undefined;
}) {
  const profit = toNumber(balance.equity) - toNumber(balance.starting_cash);
  return (
    <Stats
      items={[
        [
          "Worth now",
          <MoneyPair key="equity" value={balance.equity} currency={currency} rate={rate} />,
        ],
        [
          "Since the start",
          <span key="profit" className={toneClass(profit)}>
            {formatMoney(profit, currency, { signed: true })}
          </span>,
        ],
        ["Cash", formatMoney(balance.cash, currency)],
        ["Charges paid", formatMoney(balance.charges_paid, currency)],
      ]}
    />
  );
}

export function AccountView({ data }: { data: AccountSnapshot }) {
  const waiting = data.orders.filter(({ status }) => isWaiting(status));
  const { total, balances } = data;
  return (
    <>
      {total ? (
        <>
          <Stats
            items={[
              ["Whole account", <WholeAccount key="whole" balances={balances} total={total} />],
            ]}
          />
          {balances.map((balance) => (
            <section
              key={balance.currency}
              aria-label={currencyName(balance.currency)}
              className="border-t"
            >
              <BalanceStats
                balance={balance}
                currency={balance.currency}
                rate={rateOf(data, balance.currency)}
              />
            </section>
          ))}
        </>
      ) : (
        <BalanceStats balance={data} currency="INR" rate={undefined} />
      )}
      {data.positions.length > 0 && (
        <div className="border-t">
          <Table
            label="Positions"
            rows={data.positions}
            rowKey={({ symbol }) => symbol}
            columns={POSITIONS}
          />
        </div>
      )}
      {waiting.length > 0 && (
        <ul className="border-t px-3 py-2">
          {waiting.slice(0, 10).map((order) => (
            <li key={order.id} className="flex justify-between gap-2">
              <span>{orderName(order)}</span>
              <span className="text-muted-foreground">{statusWord(order)}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function MeasuresView({ data }: { data: ReturnType<typeof measures> }) {
  const { total_return, max_drawdown, benchmark } = data;
  // Before the second session every figure is missing for the same reason.
  if (total_return.value === null) {
    return <Note>Too early to measure a return. {total_return.reason}</Note>;
  }
  return (
    <Stats
      items={[
        ["Return after charges", <Change key="own" value={inPercent(total_return.value)} />],
        [
          "Holding every stock equally",
          <Change key="benchmark" value={inPercent(benchmark.total_return.value)} />,
        ],
        ["Deepest fall", formatPercent(inPercent(max_drawdown.value))],
        ["Sessions", formatQuantity(data.sessions)],
      ]}
    />
  );
}

const STATUS: Record<ResearchStatus, string> = {
  queued: "Waiting to start",
  running: "The agents are at work",
  done: "Done",
  failed: "Failed",
  cancelled: "Stopped",
};
const STAGES = ["Queued", "Researching", "Report ready"] as const;
const STAGE_OF: Partial<Record<ResearchStatus, number>> = { queued: 0, running: 1, done: 2 };

/** Follows a run from the moment it starts, and shows the report in the same place once it is done. */
export function ResearchView({ id }: { id: string }) {
  const { data, error } = useResearchReport(id);
  const gone = useResearchRefusal(id);
  if (!data) {
    if (gone) return <Note>This research run is no longer kept.</Note>;
    return <Note>{error ? errorMessage(error) : "Looking up the run…"}</Note>;
  }
  const { status, report } = data.data;
  if (report) return <Report report={report} />;
  const stage = STAGE_OF[status];
  return (
    <div className="flex flex-col items-start gap-2.5 px-3 py-2.5">
      <p role="status" className="font-medium">
        {STATUS[status]}
      </p>
      {stage === undefined ? (
        <p className="break-words text-muted-foreground">{data.summary}</p>
      ) : (
        <ol className="grid w-full grid-cols-3 gap-1.5 text-xs">
          {STAGES.map((name, index) => (
            <li
              key={name}
              aria-current={index === stage ? "step" : undefined}
              className={cn(
                "border-t-2 pt-1",
                index <= stage ? "border-primary" : "text-muted-foreground",
                index === stage && "animate-pulse font-medium",
              )}
            >
              {name}
            </li>
          ))}
        </ol>
      )}
      {isActive(status) && <StopResearch id={id} />}
    </div>
  );
}

function StopResearch({ id }: { id: string }) {
  const { mutate, isPending, isSuccess, error } = useCancelResearch();
  const refusal = useRefusal("trader", "Stopping research");
  if (refusal) return null;
  return (
    <>
      <Button
        size="xs"
        variant="outline"
        disabled={isPending || isSuccess}
        onClick={() => mutate(id)}
      >
        {isPending || isSuccess ? "Stopping…" : "Stop research"}
      </Button>
      {error && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </>
  );
}

/** The plan of a run. The person ticks who runs; only their press starts it. */
export function ResearchPlanView({ plan }: { plan: ResearchPlan }) {
  const id = useId();
  const [left, setLeft] = useState<readonly string[]>([]);
  const refusal = useRefusal("trader", "Starting research");
  const { mutate, data, isPending, error } = useStartResearch();
  if (data) return <ResearchView id={data.data.run_id} />;
  return (
    <div className="flex flex-col items-start gap-2.5 px-3 py-2.5">
      <fieldset className="grid gap-2">
        <legend className="pb-1.5 font-medium">Researchers</legend>
        {plan.steps.map((step) => (
          <div key={step.name} className="flex items-start gap-2">
            <Checkbox
              id={`${id}-${step.name}`}
              className="mt-0.5"
              checked={!left.includes(step.name)}
              disabled={!step.optional}
              onCheckedChange={(on) =>
                setLeft((out) =>
                  on === true ? out.filter((name) => name !== step.name) : [...out, step.name],
                )
              }
            />
            <label htmlFor={`${id}-${step.name}`}>
              <span className="font-medium">{step.title}</span>
              {!step.optional && " (always runs)"}
              <span className="block text-xs text-muted-foreground">
                {step.does}. Reads: {step.sources.join(", ")}.
              </span>
            </label>
          </div>
        ))}
      </fieldset>
      <p className="text-xs text-muted-foreground">{plan.reviewer}</p>
      {plan.gaps.length > 0 && (
        <div>
          <p className="font-medium">Known gaps</p>
          <ul className="list-disc pl-4 text-xs text-muted-foreground">
            {plan.gaps.map((gap) => (
              <li key={gap}>{gap}</li>
            ))}
          </ul>
        </div>
      )}
      <p>{plan.cost}</p>
      {refusal ? (
        <p className="text-muted-foreground">{refusal}</p>
      ) : (
        <Button
          size="sm"
          disabled={isPending}
          onClick={() =>
            mutate({
              symbol: plan.symbol,
              question: plan.question,
              researchers: plan.steps.map(({ name }) => name).filter((n) => !left.includes(n)),
            })
          }
        >
          {isPending ? "Starting…" : "Start research"}
        </Button>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </div>
  );
}

const USUAL_DAYS = 30;
export interface ScheduleProposal {
  text: string;
  at: string;
  weekdays: number[];
}

/** A schedule that the chat suggests. Only the person's press saves it. */
export function ScheduleView({ id, proposal }: { id: string; proposal: ScheduleProposal }) {
  const { text, at, weekdays } = proposal;
  const answer = useProposals(({ answers }) => answers[id]);
  const refusal = useRefusal("trader", "Saving a schedule");
  const { mutate, isPending, error } = useCreateGoal();
  return (
    <div className="flex flex-col items-start gap-2 px-3 py-2.5">
      <p className="font-medium">{scheduleText({ at, weekdays })}</p>
      <p className="break-words">
        <bdi>{text}</bdi>
      </p>
      <p className="text-xs text-muted-foreground">
        Runs for {USUAL_DAYS} days. It only reads: it can’t draft or place an order.
      </p>
      <p role="status" className="text-muted-foreground">
        {answer === "done" && "Saved. Find it under Schedules."}
        {answer === "dismissed" && "You dismissed this. Nothing was saved."}
        {!answer && (refusal ?? "Nothing is saved until you confirm.")}
      </p>
      {!answer && !refusal && (
        <div className="flex gap-2">
          <Button
            size="sm"
            disabled={isPending}
            onClick={() =>
              mutate(
                { text, at, weekdays, ends_on: indiaDay(Date.now(), USUAL_DAYS) },
                { onSuccess: () => answerProposal(id, "done") },
              )
            }
          >
            Save schedule
          </Button>
          <Button size="sm" variant="outline" onClick={() => answerProposal(id, "dismissed")}>
            Dismiss
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </div>
  );
}

const SIDES: readonly (readonly [ResearchSide, string])[] = [
  ["for", "For the stock"],
  ["against", "Against the stock"],
  ["neutral", "Other facts"],
];
const SHOWN = 4;
const HEADLINES = "Related headlines, not checked";

/** Every word of a claim is outside text. React shows it as it is, never as markup. */
function Report({ report }: { report: ResearchReport }) {
  const titleOf = (id: string) => report.sources.find((source) => source.id === id)?.title ?? id;
  return (
    <>
      <div className="flex flex-col gap-3 px-3 py-2.5">
        {[...SIDES, ["headlines", HEADLINES] as const].map(([side, title]) => {
          const claims = report.claims.filter((claim) =>
            side === "headlines" ? isHeadline(claim) : claim.side === side && !isHeadline(claim),
          );
          if (!claims.length) return null;
          return (
            <section key={side} aria-label={title}>
              <h4 className="font-medium">
                {title} <span className="text-muted-foreground">({claims.length})</span>
              </h4>
              <ul className="flex list-disc flex-col gap-1 pt-1 pl-4">
                {claims.slice(0, SHOWN).map((claim) => (
                  <li key={claim.text}>
                    {withPlainDates(claim.text)}
                    <span className="block text-xs text-muted-foreground">
                      {claim.opinion && "Opinion. "}
                      {claim.confidence.charAt(0).toUpperCase() + claim.confidence.slice(1)}{" "}
                      confidence. Source: {claim.sources.map(titleOf).join("; ")}
                    </span>
                  </li>
                ))}
              </ul>
              {claims.length > SHOWN && (
                <p className="pt-1 text-xs text-muted-foreground">
                  {claims.length - SHOWN} more in the full report.
                </p>
              )}
            </section>
          );
        })}
      </div>
      {report.points_to_weigh.length > 0 && (
        <Note>{withPlainDates(report.points_to_weigh.join(" "))}</Note>
      )}
    </>
  );
}

export function ResearchRunsView({
  runs,
  onOpen,
}: {
  runs: readonly ResearchRun[];
  onOpen: (id: string) => void;
}) {
  return (
    <ul className="divide-y">
      {runs.map((run) => (
        <li key={run.run_id} className="flex items-center justify-between gap-2 px-3 py-1.5">
          <span className="min-w-0">
            <SymbolName symbol={toKey(run.symbol)} className="font-medium" />
            <span className="block text-xs text-muted-foreground">
              {STATUS[run.status]}, {formatDateTime(run.created_at)}
            </span>
          </span>
          <Button size="xs" variant="outline" onClick={() => onOpen(run.run_id)}>
            Open <span className="sr-only">research on {labelOf(toKey(run.symbol))}</span>
          </Button>
        </li>
      ))}
    </ul>
  );
}

const ALERT_STATUS = { active: "On", paused: "Paused", done: "Done", archived: "Done" } as const;

export function AlertsView({ alerts }: { alerts: readonly ServerAlert[] }) {
  return (
    <ul className="divide-y">
      {alerts.map((alert) => (
        <li key={alert.id} className="flex justify-between gap-2 px-3 py-1.5">
          <span>
            {alert.instrument_id && (
              <span className="font-medium">{labelOf(toKey(alert.instrument_id))}: </span>
            )}
            {triggerText(alert.trigger)}
          </span>
          <span className="shrink-0 text-muted-foreground">{ALERT_STATUS[alert.status]}</span>
        </li>
      ))}
    </ul>
  );
}
