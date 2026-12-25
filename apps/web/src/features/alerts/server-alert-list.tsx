import {
  BellIcon,
  BellOffIcon,
  BellRingIcon,
  PanelRightOpenIcon,
  PauseIcon,
  PlayIcon,
  Trash2Icon,
} from "lucide-react";

import { errorMessage } from "@/api/client";
import { useRefusal } from "@/api/roles";
import {
  LIST_LIMIT,
  useDeleteAlert,
  useServerAlerts,
  useSetAlertEnabled,
} from "@/api/tool-queries";
import type { ServerAlert } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { triggerText } from "@/lib/alert-trigger";
import { formatDateTime } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { openDrawer } from "@/workspace/drawer-store";

import { ownName } from "./server-rules";

export function ServerAlertList() {
  const { data, error, refetch } = useServerAlerts();
  const mayChange = useRefusal("trader", "Changing alerts") === null;
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading alerts" rows={3} />
    );
  }
  const { alerts } = data.data;
  return (
    <>
      {error && (
        <p role="alert" className="px-2.5 py-1.5 text-xs text-destructive">
          Last refresh failed. This list may be old.
        </p>
      )}
      {alerts.length ? (
        <ul aria-label="Alerts">
          {alerts.map((alert) => (
            <AlertRow key={alert.id} alert={alert} mayChange={mayChange} />
          ))}
        </ul>
      ) : (
        <p className="px-2.5 py-3 text-muted-foreground">
          {mayChange
            ? "No alerts yet. Choose a condition above, and you get a message when it comes true."
            : "No alerts yet."}
        </p>
      )}
      {alerts.length >= LIST_LIMIT && (
        <p className="px-2.5 py-1.5 text-xs text-muted-foreground">
          Only the newest {LIST_LIMIT} are shown.
        </p>
      )}
    </>
  );
}

const STATUS = {
  active: { text: "Waiting", icon: BellIcon },
  paused: { text: "Paused", icon: BellOffIcon },
  done: { text: "Triggered and ended", icon: BellRingIcon },
  archived: { text: "Deleted", icon: BellOffIcon },
} as const;

function AlertRow({ alert, mayChange }: { alert: ServerAlert; mayChange: boolean }) {
  const setEnabled = useSetAlertEnabled();
  const remove = useDeleteAlert();
  const busy = setEnabled.isPending || remove.isPending;
  const error = setEnabled.error ?? remove.error;
  const { id, status, instrument_id, expires_at } = alert;
  const onlyOnSample = status === "active" && alert.repeat === "once" && alert.fired_on_sample;
  const { icon: Icon } = STATUS[onlyOnSample ? "done" : status];
  const text = onlyOnSample
    ? "Triggered on sample prices, still waiting for real ones"
    : STATUS[status].text;
  const noStock = alert.trigger.kind === "daily_loss" ? "Account" : "Any stock";
  const stock = instrument_id ? labelOf(instrument_id) : noStock;
  const rule = triggerText(alert.trigger);
  const name = ownName(alert);
  const label = `${stock}, ${rule}`;
  const isActive = status === "active";
  const resume = status === "done" ? "Set again" : "Resume";

  return (
    <li className="border-b px-2.5 py-1.5">
      <div className="flex items-center gap-2">
        <Icon
          aria-hidden
          className={
            status === "done" || onlyOnSample
              ? "size-4 shrink-0 text-primary"
              : "size-4 shrink-0 text-muted-foreground"
          }
        />
        <div className="min-w-0 flex-1 break-words">
          <p>
            <span className="font-medium">{stock}</span> {rule}
          </p>
          {name && <p className="text-xs">{name}</p>}
          <p className="text-xs text-muted-foreground">
            {text}
            {alert.repeat === "every" && ", every time"}
            {expires_at && `, until ${formatDateTime(expires_at)}`}
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={`Inspect ${label}`}
          title="Inspect alert details"
          onClick={() => openDrawer("alert", id)}
        >
          <PanelRightOpenIcon />
        </Button>
        {mayChange && (
          <>
            <Button
              variant="ghost"
              size="icon-xs"
              disabled={busy}
              aria-label={`${isActive ? "Pause" : resume}: ${label}`}
              title={isActive ? "Pause" : resume}
              onClick={() => {
                remove.reset();
                setEnabled.mutate({ id, enabled: !isActive });
              }}
            >
              {isActive ? <PauseIcon /> : <PlayIcon />}
            </Button>
            <Button
              variant="ghost"
              size="icon-xs"
              disabled={busy}
              aria-label={`Delete: ${label}`}
              title="Delete"
              onClick={() => {
                setEnabled.reset();
                remove.mutate(id);
              }}
            >
              <Trash2Icon />
            </Button>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-1 text-xs text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </li>
  );
}
