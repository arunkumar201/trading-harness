import { type ReactNode, type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import type { ModelReport, StageRequest, TrainedModel } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDate, formatDateTime, formatQuantity } from "@/lib/format";

import { CalibrationPlot } from "./calibration-plot";
import { CheckCount, StageBadge } from "./model-bits";
import { useModel } from "./queries";
import { comparedName, FEATURES, HEADS, rangeOf, score, sentence, sessions, share } from "./words";

/** One model: its checks, the simple rules it had to beat, its calibration, and what it is used for. */
export function ModelDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error, refetch } = useModel(id);
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="top-0 right-0 left-auto flex h-dvh max-w-full translate-x-0 translate-y-0 flex-col gap-0 rounded-none p-0 sm:max-w-2xl">
        <DialogHeader className="shrink-0 border-b p-4 pr-10 text-left">
          <div className="flex flex-wrap items-center gap-2">
            <DialogTitle className="text-base">
              {data ? `Model for ${sessions(data.model.horizon)} ahead` : "Model"}
            </DialogTitle>
            {data && <StageBadge model={data.model} />}
            {data?.model.is_sample && <SampleBadge label="Made-up prices" />}
          </div>
          <DialogDescription>
            {id}
            {data && `. ${FEATURES[data.model.features]}.`}
          </DialogDescription>
        </DialogHeader>
        <div className="@container grid min-h-0 flex-1 content-start gap-5 overflow-y-auto p-4 text-sm">
          {!data && !error && <LoadingState label="Loading the model" />}
          {!data && error && <ErrorState error={error} onRetry={() => void refetch()} />}
          {data && (
            <>
              <StageForm model={data.model} />
              {data.report ? (
                <Report report={data.report} model={data.model} />
              ) : (
                <p className="text-muted-foreground">
                  The test report of this older model was not kept. Train a new one to see it.
                </p>
              )}
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

const STEPS: Record<StageRequest["stage"], { button: string; about: string }> = {
  active: {
    button: "Promote",
    about: "Its forecasts become the ones in use. The model in use now for this forecast retires.",
  },
  shadow: {
    button: "Put on trial",
    about: "It forecasts each evening, marked as experimental, so that results can be compared.",
  },
  retired: { button: "Retire", about: "It makes no more forecasts, and can't come back." },
};

function StageForm({ model }: { model: TrainedModel }) {
  const api = useApi();
  const id = useId();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [asked, setAsked] = useState<StageRequest["stage"] | null>(null);
  const [reason, setReason] = useState("");
  const failed = model.failed_checks.length;
  const steps = (["active", "shadow", "retired"] as const).filter((step) => step !== model.stage);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!asked || reason.trim().length < 3) return;
    if (await action.run(() => api.moveModel(model.id, { stage: asked, reason: reason.trim() }))) {
      setAsked(null);
      setReason("");
    }
  };
  return (
    <section aria-label="What it is used for" className="grid gap-2">
      <p className="text-muted-foreground">
        {model.stage_reason}. By {model.stage_by},{" "}
        {formatDateTime(model.stage_at, { zoneName: true })}.
      </p>
      {model.moving_to && <p role="status">The worker is making the change.</p>}
      {model.stage !== "retired" && !model.moving_to && (
        <div className="flex flex-wrap gap-2">
          {steps.map((step) => (
            <Button
              key={step}
              size="sm"
              variant={step === "active" ? "default" : "outline"}
              disabled={action.busy || (step === "active" && !model.approved)}
              aria-describedby={
                step === "active" && !model.approved ? `${id}-not-approved` : undefined
              }
              onClick={() => {
                action.clear();
                setAsked(step);
              }}
            >
              {STEPS[step].button}
            </Button>
          ))}
        </div>
      )}
      {!model.approved && model.stage !== "retired" && (
        <p id={`${id}-not-approved`}>
          It can't be promoted: {failed} {failed === 1 ? "check" : "checks"} failed.
        </p>
      )}
      {asked && (
        <form
          onSubmit={(event) => void submit(event)}
          aria-label={STEPS[asked].button}
          className="grid gap-2 rounded-md border p-3"
        >
          <p>{STEPS[asked].about}</p>
          <Label htmlFor={`${id}-reason`}>Why, for the audit log</Label>
          <Input
            id={`${id}-reason`}
            value={reason}
            maxLength={300}
            required
            minLength={3}
            onChange={(event) => setReason(event.target.value)}
            className="h-8"
          />
          <div className="flex gap-2">
            <Button
              ref={button}
              type="submit"
              size="sm"
              disabled={action.busy || reason.trim().length < 3}
            >
              {STEPS[asked].button}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={action.busy}
              onClick={() => setAsked(null)}
            >
              Go back
            </Button>
          </div>
        </form>
      )}
      <ActionResult action={action} button={button} />
    </section>
  );
}

function Report({ report, model }: { report: ModelReport; model: TrainedModel }) {
  const failed = report.checks.filter(({ passed }) => !passed);
  const passed = report.checks.filter((check) => check.passed);
  return (
    <>
      <Part title="Checks">
        <p className="text-muted-foreground">
          <CheckCount model={model} />. Every one must pass before a model can be promoted.
        </p>
        {failed.length > 0 && <Checks title="Failed" checks={failed} />}
        {passed.length > 0 && (
          <details>
            <summary className="cursor-pointer rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
              {passed.length} passed
            </summary>
            <Checks title="Passed" checks={passed} />
          </details>
        )}
      </Part>
      {report.challenge && (
        <Part title="Alpha158 inputs against our own">
          <p>
            Per trade after costs, it earned {share(report.challenge.challenger_net)} with them and{" "}
            {share(report.challenge.core_net)} without, on the same{" "}
            {formatQuantity(report.challenge.sessions)} sessions. The difference is{" "}
            {rangeOf(report.challenge.net_gain, (value) => share(value))}.
          </p>
        </Part>
      )}
      <Part title="Against simple rules, on sessions it had not seen">
        <Scroll label="Against simple rules">
          <table className="data-table">
            <caption className="sr-only">Results in the test, with a 90% range</caption>
            <thead>
              <tr>
                <th scope="col">Rule</th>
                <th scope="col" className="num">
                  Return per trade, after costs
                </th>
                <th scope="col" className="num">
                  Rank correlation
                </th>
                <th scope="col" className="num">
                  Error (lower is better)
                </th>
              </tr>
            </thead>
            <tbody>
              {report.compared.map((row) => (
                <tr key={row.name} className={row.is_model ? "font-medium" : undefined}>
                  <th scope="row" className="static! font-[inherit]">
                    {comparedName(row.name)}
                  </th>
                  <td className="num">{rangeOf(row.net_per_period, (value) => share(value))}</td>
                  <td className="num">{rangeOf(row.rank_correlation, (value) => score(value))}</td>
                  <td className="num">{score(row.brier_score, 4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </Part>
      <Part title="Did its chances come true?">
        <div className="grid gap-4 @lg:grid-cols-3">
          {report.calibration.map((one) => (
            <CalibrationPlot key={one.head} title={HEADS[one.head]} calibration={one} />
          ))}
        </div>
      </Part>
      <Part title="Each test period">
        <Scroll label="Each test period">
          <table className="data-table">
            <caption className="sr-only">Results of each period of the test</caption>
            <thead>
              <tr>
                <th scope="col">Tested on</th>
                <th scope="col" className="num">
                  Forecasts
                </th>
                <th scope="col" className="num">
                  Return per trade, after costs
                </th>
                <th scope="col" className="num">
                  Rank correlation
                </th>
              </tr>
            </thead>
            <tbody>
              {report.periods.map((period) => (
                <tr key={period.test_start}>
                  <td>
                    {formatDate(period.test_start)} to {formatDate(period.test_end)}
                  </td>
                  <td className="num">{formatQuantity(period.test_forecasts)}</td>
                  <td className="num">{share(period.net_per_period)}</td>
                  <td className="num">{score(period.rank_correlation)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </Part>
      <Part title="What it was trained on">
        <p className="text-muted-foreground">
          {report.data_source}, {formatDate(model.train_start)} to {formatDate(model.train_end)}.{" "}
          {formatQuantity(report.instruments)} stocks, {formatQuantity(report.rows)} rows and{" "}
          {report.feature_count} inputs.
          {report.most_stocks !== null &&
            ` At any time it looked at the ${formatQuantity(report.most_stocks)} most traded stocks, also those that left later.`}
        </p>
      </Part>
    </>
  );
}

const Checks = ({ title, checks }: { title: string; checks: ModelReport["checks"] }) => (
  <ul aria-label={title} className="mt-1 grid gap-1.5">
    {checks.map(({ name, detail }) => (
      <li key={name}>
        {title}: {sentence(name)}
        <span className="block text-xs text-muted-foreground">{detail}</span>
      </li>
    ))}
  </ul>
);

const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="grid min-w-0 gap-1.5">
    <h3 className="font-medium">{title}</h3>
    {children}
  </section>
);

const Scroll = ({ label, children }: { label: string; children: ReactNode }) => (
  <div
    role="region"
    aria-label={label}
    // Scrolls, so the keyboard must be able to reach it.
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    tabIndex={0}
    className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
  >
    {children}
  </div>
);
