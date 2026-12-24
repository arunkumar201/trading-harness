import { useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useMcpKeys } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { McpKey, NewMcpKey } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDate, formatDateTime } from "@/lib/format";

import { NewKeyBox } from "./new-key-box";

const MOST_LETTERS = 60;

export function AssistantsPage() {
  // Whoever can't make a key can still see and remove the ones they made before.
  const refusal = useRefusal("trader", "Making a key for an assistant");
  const api = useApi();
  const id = useId();
  const queries = useQueryClient();
  const { data, error, refetch } = useMcpKeys();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const [made, setMade] = useState<NewMcpKey | null>(null);
  const [said, setSaid] = useState("");

  const act = async (work: () => Promise<unknown>) => {
    setSaid("");
    const done = await action.run(work);
    void queries.invalidateQueries({ queryKey: keys.mcpKeys });
    return done;
  };
  const create = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const name = String(new FormData(form).get("name") ?? "").trim();
    if (await act(async () => setMade(await api.createMcpKey(name)))) form.reset();
  };
  const remove = async ({ id: key, name }: McpKey) => {
    const done = await act(async () =>
      queries.setQueryData(keys.mcpKeys, await api.removeMcpKey(key)),
    );
    if (!done) return;
    if (made?.id === key) setMade(null);
    setSaid(`The key for ${name} is removed. It no longer opens anything.`);
    // The button that was pressed is gone.
    status.current?.focus();
  };

  return (
    <div className="grid gap-4">
      <p className="max-w-prose">
        <strong className="font-medium">It only reads and cannot trade.</strong> An assistant with a
        key can look up what you can see here, such as prices, research and what you hold at a
        connected broker. It can’t place, change or cancel an order, and it can’t change a setting.
      </p>
      {api.kind === "sample" && (
        <p className="max-w-prose text-muted-foreground">
          This is the sample, which has no server. You can see how a key is made, but it opens
          nothing.
        </p>
      )}
      {refusal ? (
        <p className="max-w-prose">{refusal}</p>
      ) : (
        <section aria-label="A new key" className="grid gap-3 rounded-lg border bg-card p-4 sm:p-5">
          <div className="grid gap-1">
            <h2 className="font-medium">A new key</h2>
            <p className="max-w-prose text-muted-foreground">
              Make one for each assistant, so that you can remove one and keep the rest. Whoever has
              a key can read as you. Changing your password removes your keys.
            </p>
          </div>
          <form onSubmit={(event) => void create(event)} className="flex flex-wrap items-end gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor={id}>Which assistant is it for?</Label>
              <Input
                id={id}
                name="name"
                required
                pattern=".*\S.*"
                title="A name of your own, such as Laptop"
                maxLength={MOST_LETTERS}
                autoComplete="off"
                className="h-8 w-72 max-w-full"
              />
            </div>
            <Button ref={button} type="submit" size="sm" disabled={action.busy}>
              Make a key
            </Button>
          </form>
          <ActionResult action={action} button={button} />
          {made && <NewKeyBox key={made.id} made={made} onClose={() => setMade(null)} />}
        </section>
      )}
      <p
        ref={status}
        tabIndex={-1}
        role="status"
        className={said ? "font-medium outline-none" : "sr-only"}
      >
        {said}
      </p>
      {!data && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!data && !error && <LoadingState label="Loading your keys" rows={2} />}
      {data?.keys.length === 0 && <p className="text-muted-foreground">You have no key yet.</p>}
      {data && data.keys.length > 0 && (
        <ul aria-label="Your keys" className="divide-y rounded-lg border bg-card">
          {data.keys.map((one) => (
            <li
              key={one.id}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3"
            >
              <div className="grid min-w-0 gap-0.5">
                <span className="font-medium break-words">{one.name}</span>
                <span className="text-muted-foreground">
                  Made {formatDate(one.created_at)}, ends {formatDate(one.expires_at)}.{" "}
                  {one.last_used_at
                    ? `Last used ${formatDateTime(one.last_used_at)}.`
                    : "Never used."}
                </span>
              </div>
              <Button
                size="sm"
                variant="outline"
                disabled={action.busy}
                aria-label={`Remove the key for ${one.name}`}
                onClick={() => void remove(one)}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
