import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { JOB_STATUSES } from "@/api/http/platform-shapes";
import { PLATFORM_KEY, useJobs } from "@/api/platform-queries";
import type { JobStatus, PlatformJob } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { zoneTitle } from "@/lib/display";
import { formatDateTime, formatQuantity } from "@/lib/format";

import { useJobParams } from "./url-params";

const PAGE = 50;

const STATUS: Record<JobStatus, string> = {
  queued: "Waiting",
  running: "Running",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

type Act = "retry" | "cancel";

const canAct = ({ status, cancel_requested }: PlatformJob): Act | null => {
  if (status === "failed" || status === "cancelled") return "retry";
  return status !== "done" && !cancel_requested ? "cancel" : null;
};

export function JobsTab() {
  const [{ status, kind, page }, setParams] = useJobParams();
  const at = Math.max(1, page);
  const { data, error, refetch } = useJobs({ status, kind, offset: (at - 1) * PAGE, limit: PAGE });
  const [asked, setAsked] = useState<{ job: PlatformJob; act: Act } | null>(null);
  const [done, setDone] = useState("");
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading jobs" />;
  }
  const { jobs, total, counts, kinds } = data;
  const pages = Math.max(1, Math.ceil(total / PAGE));
  return (
    <>
      <div className="flex min-h-9 flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-1 text-xs">
        <Choice
          label="State"
          all="Every state"
          value={status}
          options={JOB_STATUSES.map((id) => [id, `${STATUS[id]} (${formatQuantity(counts[id])})`])}
          onChange={(value) =>
            void setParams({ status: JOB_STATUSES.find((id) => id === value) ?? null, page: null })
          }
        />
        <Choice
          label="Kind"
          all="Every kind"
          value={kind}
          options={kinds.map((id) => [id, id])}
          onChange={(value) => void setParams({ kind: value, page: null })}
        />
        <span role="status" className="text-muted-foreground">
          {done || `${formatQuantity(total)} jobs`}
        </span>
        {error && (
          <span role="alert" className="text-destructive">
            The last refresh failed. This list may be old.
          </span>
        )}
      </div>
      {jobs.length ? (
        <JobTable jobs={jobs} onAct={(job, act) => setAsked({ job, act })} />
      ) : (
        <EmptyState title={status === "failed" ? "No failed jobs" : "No jobs here"} />
      )}
      {pages > 1 && (
        <div className="flex items-center gap-2 border-t px-3 py-1 text-xs">
          <Button
            size="xs"
            variant="outline"
            disabled={at <= 1}
            onClick={() => void setParams({ page: at - 1 })}
          >
            Newer
          </Button>
          <span>
            Page {at} of {pages}
          </span>
          <Button
            size="xs"
            variant="outline"
            disabled={at >= pages}
            onClick={() => void setParams({ page: at + 1 })}
          >
            Older
          </Button>
        </div>
      )}
      {asked && (
        <ActDialog
          {...asked}
          onClose={(words) => {
            setAsked(null);
            if (words) setDone(words);
          }}
        />
      )}
    </>
  );
}

function Choice({
  label,
  all,
  value,
  options,
  onChange,
}: {
  label: string;
  all: string;
  value: string | null;
  options: readonly (readonly [string, string])[];
  onChange: (value: string | null) => void;
}) {
  const id = useId();
  return (
    <span>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <select
        id={id}
        value={value ?? ""}
        onChange={(event) => onChange(event.target.value || null)}
        className="h-7 max-w-52 rounded-md border border-input bg-card px-2 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        <option value="">{all}</option>
        {options.map(([name, words]) => (
          <option key={name} value={name}>
            {words}
          </option>
        ))}
      </select>
    </span>
  );
}

function JobTable({
  jobs,
  onAct,
}: {
  jobs: readonly PlatformJob[];
  onAct: (job: PlatformJob, act: Act) => void;
}) {
  return (
    <table className="data-table">
      <caption className="sr-only">Background jobs, the last changed first</caption>
      <thead>
        <tr>
          <th scope="col">Job</th>
          <th scope="col" className="w-px">
            State
          </th>
          <th scope="col" className="num hidden w-px @lg:table-cell">
            Tries
          </th>
          <th scope="col" className="hidden w-px @xl:table-cell">
            Changed, {zoneTitle()}
          </th>
          <th scope="col" className="w-px">
            <span className="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {jobs.map((job) => {
          const { key, kind, status, attempts, max_attempts, error, updated_at } = job;
          const act = canAct(job);
          return (
            <tr key={key}>
              <th scope="row" className="static! py-1 font-normal whitespace-normal!">
                <span className="font-medium">{kind}</span>{" "}
                <span className="text-xs wrap-anywhere text-muted-foreground">{key}</span>
                {error && <span className="block text-xs wrap-anywhere">{error}</span>}
                <span className="block text-xs text-muted-foreground @xl:hidden">
                  {formatDateTime(updated_at, { zoneName: true })}
                </span>
              </th>
              <td>{job.cancel_requested && status === "running" ? "Stopping" : STATUS[status]}</td>
              <td className="num hidden @lg:table-cell">
                {attempts} of {max_attempts}
              </td>
              <td className="hidden text-muted-foreground @xl:table-cell">
                {formatDateTime(updated_at)}
              </td>
              <td>
                {act && (
                  <Button size="xs" variant="outline" onClick={() => onAct(job, act)}>
                    {act === "retry" ? "Run again" : "Cancel"}{" "}
                    <span className="sr-only">{key}</span>
                  </Button>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

const WORDS = {
  retry: {
    title: "Run this job again?",
    text: "It starts from the beginning. The worker takes it when it has time.",
    button: "Run it again",
    done: "is waiting to run again.",
  },
  cancel: {
    title: "Cancel this job?",
    text: "A waiting job ends at once, and a running one within seconds. You can run it again later.",
    button: "Cancel the job",
    done: "was told to stop.",
  },
} as const;

function ActDialog({
  job,
  act,
  onClose,
}: {
  job: PlatformJob;
  act: Act;
  onClose: (words?: string) => void;
}) {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const { title, text, button: doIt, done } = WORDS[act];
  const run = async () => {
    const made = await action.run(() =>
      act === "retry" ? api.retryJob(job.key) : api.cancelJob(job.key),
    );
    void queries.invalidateQueries({ queryKey: PLATFORM_KEY });
    if (made) onClose(`${job.key} ${done}`);
  };
  return (
    <Dialog open onOpenChange={(open) => !open && !action.busy && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{text}</DialogDescription>
        </DialogHeader>
        <p className="wrap-anywhere">{job.key}</p>
        <ActionResult action={action} button={button} />
        <DialogFooter>
          <Button variant="outline" disabled={action.busy} onClick={() => onClose()}>
            Keep it as it is
          </Button>
          <Button ref={button} disabled={action.busy} onClick={() => void run()}>
            {doIt}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
