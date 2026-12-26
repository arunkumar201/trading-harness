import { useRef } from "react";

import { useApi } from "@/api/context";
import type { ModelTraining } from "@/api/types";
import { Button } from "@/components/ui/button";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { zoneTitle } from "@/lib/display";
import { formatDateTime } from "@/lib/format";

import { FEATURES, JOB_STATES, sessions } from "./words";

const SHOWN = 5;
const isActive = ({ state }: ModelTraining) => state === "queued" || state === "running";

interface Props {
  trainings: readonly ModelTraining[];
  onOpen: (model: string) => void;
}

/** What waits and runs, and how the last ones ended. */
export function Trainings({ trainings, onOpen }: Props) {
  const api = useApi();
  const action = useAdminAction();
  const pressed = useRef<HTMLButtonElement | null>(null);
  if (!trainings.length) return null;
  const shown = trainings.filter((one, at) => isActive(one) || at < SHOWN);
  return (
    <section aria-label="Trainings" className="border-b">
      <table className="data-table">
        <caption className="px-2.5 pt-2 pb-1 text-left font-medium">Trainings</caption>
        <thead>
          <tr>
            <th scope="col">Asked for, {zoneTitle()}</th>
            <th scope="col">Forecast</th>
            <th scope="col">State</th>
            <th scope="col">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {shown.map((one) => (
            <tr key={one.id}>
              <td>{formatDateTime(one.asked_at)}</td>
              <td className="whitespace-normal!">
                {sessions(one.horizon)}
                <span className="block text-xs text-muted-foreground">
                  {FEATURES[one.features]}, by {one.by}
                </span>
              </td>
              <td className="whitespace-normal!">
                {one.cancel_requested && isActive(one) ? "Stopping" : JOB_STATES[one.state]}
                {one.error && (
                  <span className="block text-xs text-muted-foreground">{one.error}</span>
                )}
                {one.is_new === false && (
                  <span className="block text-xs text-muted-foreground">
                    The same data and settings gave the same model as before.
                  </span>
                )}
              </td>
              <td className="text-right">
                {isActive(one) && (
                  <Button
                    size="xs"
                    variant="outline"
                    disabled={action.busy || one.cancel_requested}
                    onClick={(event) => {
                      pressed.current = event.currentTarget;
                      void action.run(() => api.cancelTraining(one.id));
                    }}
                  >
                    Cancel
                  </Button>
                )}
                {one.model && (
                  <Button
                    size="xs"
                    variant="outline"
                    onClick={() => one.model && onOpen(one.model)}
                  >
                    See its tests
                  </Button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="px-3">
        <ActionResult action={action} button={pressed} />
      </div>
    </section>
  );
}
