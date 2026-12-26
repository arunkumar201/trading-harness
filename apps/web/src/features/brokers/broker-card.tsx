import { useQueryClient } from "@tanstack/react-query";
import { GlobeIcon, LandmarkIcon } from "lucide-react";
import { useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { useApi } from "@/api/context";
import { keys } from "@/api/queries";
import type { Broker } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDateTime } from "@/lib/format";

import { Holdings } from "./holdings";
import { PracticeLogin } from "./practice-login";

const STATES: Record<Broker["state"], string> = {
  not_connected: "Not connected",
  waiting: "Waiting for the login",
  connected: "Connected",
  login_needed: "Log in for today",
};

const STATE_VARIANT: Record<Broker["state"], "outline" | "secondary" | "up" | "warning"> = {
  not_connected: "outline",
  waiting: "secondary",
  connected: "up",
  login_needed: "warning",
};

export function BrokerCard({ broker, mayChange }: { broker: Broker; mayChange: boolean }) {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const status = useRef<HTMLParagraphElement>(null);
  /** The login that is open now, by the `state` it has to send back. */
  const [login, setLogin] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const { id, title, state } = broker;
  const isIndia = broker.currencies.every((one) => one === "INR");
  const Icon = isIndia ? LandmarkIcon : GlobeIcon;

  const act = async (work: () => Promise<unknown>) => {
    setSaid("");
    const done = await action.run(work);
    // Also after a failure: a call that timed out may have gone through.
    void queries.invalidateQueries({ queryKey: keys.brokers });
    return done;
  };
  const show = async (answer: Promise<Broker[]>) => {
    const brokers = await answer;
    // What was held before a change must not show after it.
    queries.removeQueries({ queryKey: keys.brokerPortfolio(id) });
    queries.setQueryData(keys.brokers, brokers);
  };
  const connect = () =>
    act(async () => {
      const started = await api.connectBroker(id);
      // shortcut: practice brokers only, add the way back from a broker's own page with the first real one
      if (started.login_url !== null) {
        throw new ApiError("unsupported", "This app can’t open that broker’s own login yet.");
      }
      setLogin(started.state);
    });
  const allow = async () => {
    if (login === null) return;
    const code = "practice";
    if (!(await act(() => show(api.finishBrokerLogin(id, { state: login, code }))))) return;
    setLogin(null);
    setSaid("Connected.");
  };
  const disconnect = async () => {
    if (!(await act(() => show(api.disconnectBroker(id))))) return;
    setSaid("Disconnected. The app no longer reads from it.");
    // The button that was pressed is gone.
    status.current?.focus();
  };

  return (
    <article
      aria-label={title}
      className="grid min-w-0 gap-3.5 rounded-xl border border-border bg-card p-4 text-card-foreground shadow-2xs sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2.5">
        <div className="flex min-w-0 items-start gap-3">
          <div className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted text-muted-foreground">
            <Icon aria-hidden className="size-4" />
          </div>
          <div className="grid min-w-0 gap-1">
            <h3 className="flex flex-wrap items-center gap-2 font-semibold text-foreground">
              <span>{title}</span>
              <Badge variant={STATE_VARIANT[state]}>{STATES[state]}</Badge>
              {broker.sample && <SampleBadge label="Practice data" />}
            </h3>
            <p className="text-xs text-muted-foreground">
              {broker.markets.join(", ")}. In {broker.currencies.join(" and ")}.
            </p>
          </div>
        </div>
        {(mayChange || state === "connected" || state === "login_needed") && (
          <div className="flex flex-wrap gap-2">
            {mayChange && state !== "connected" && (
              <Button ref={button} size="sm" disabled={action.busy} onClick={() => void connect()}>
                {state === "login_needed" ? "Log in for today" : "Connect"}
              </Button>
            )}
            {(state === "connected" || state === "login_needed") && (
              <Button
                size="sm"
                variant="outline"
                disabled={action.busy}
                onClick={() => void disconnect()}
              >
                Disconnect
              </Button>
            )}
          </div>
        )}
      </div>

      <p className="max-w-prose text-sm text-foreground">{broker.notice}</p>

      {state === "connected" && (
        <p className="text-xs text-muted-foreground tabular-nums">
          Account {broker.account_label}. This login ends{" "}
          {formatDateTime(broker.expires_at, { zoneName: true })}.
        </p>
      )}
      {state === "login_needed" && (
        <p className="text-xs text-warning tabular-nums">
          The last login ended {formatDateTime(broker.expires_at, { zoneName: true })}. What you
          hold shows again after today’s login.
        </p>
      )}

      {login === null ? (
        <ActionResult action={action} button={button} />
      ) : (
        <PracticeLogin
          title={title}
          busy={action.busy}
          error={action.error}
          onAllow={() => void allow()}
          onClose={() => {
            setLogin(null);
            action.clear();
          }}
          onClosed={() => (button.current ?? status.current)?.focus()}
        />
      )}

      <p
        ref={status}
        tabIndex={-1}
        role="status"
        className={said ? "text-sm font-medium text-foreground outline-none" : "sr-only"}
      >
        {said}
      </p>

      {state === "connected" && <Holdings broker={broker} />}
    </article>
  );
}
