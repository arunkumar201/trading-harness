import { useQueryClient } from "@tanstack/react-query";
import { FlaskConicalIcon, KeyRoundIcon, ShieldCheckIcon } from "lucide-react";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useMcpKeys } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { McpKey, NewMcpKey } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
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
    <div className="grid gap-5">
      <Alert variant="info">
        <ShieldCheckIcon aria-hidden />
        <AlertTitle>It only reads and cannot trade.</AlertTitle>
        <AlertDescription>
          An assistant with a key can look up what you can see here, such as prices, research and
          what you hold at a connected broker. It can’t place, change or cancel an order, and it
          can’t change a setting.
        </AlertDescription>
      </Alert>

      {api.kind === "sample" && (
        <Alert variant="sample">
          <FlaskConicalIcon aria-hidden />
          <AlertDescription>
            This is the sample, which has no server. You can see how a key is made, but it opens
            nothing.
          </AlertDescription>
        </Alert>
      )}

      {refusal ? (
        <Alert>
          <AlertDescription className="text-foreground">{refusal}</AlertDescription>
        </Alert>
      ) : (
        <section aria-label="A new key">
          <Card className="gap-4 py-5">
            <CardHeader>
              <CardTitle>
                <h2 className="text-base leading-snug font-semibold tracking-tight">A new key</h2>
              </CardTitle>
              <CardDescription className="max-w-prose">
                Make one for each assistant, so that you can remove one and keep the rest. Whoever
                has a key can read as you. Changing your password, signing out everywhere else or
                turning on two-step sign-in removes your keys.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <form
                onSubmit={(event) => void create(event)}
                className="flex flex-wrap items-end gap-3"
              >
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
            </CardContent>
          </Card>
        </section>
      )}

      <p
        ref={status}
        tabIndex={-1}
        role="status"
        className={said ? "font-medium text-foreground outline-none" : "sr-only"}
      >
        {said}
      </p>

      {!data && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!data && !error && <LoadingState label="Loading your keys" rows={2} />}
      {data?.keys.length === 0 && (
        <EmptyState title="You have no key yet." className="py-3">
          Create a read-only MCP key above to connect an external assistant.
        </EmptyState>
      )}
      {data && data.keys.length > 0 && (
        <Card className="gap-0 overflow-hidden py-0">
          <CardContent className="px-0">
            <ul aria-label="Your keys" className="divide-y divide-border">
              {data.keys.map((one) => (
                <li
                  key={one.id}
                  className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3.5 sm:px-5"
                >
                  <div className="flex min-w-0 items-start gap-3">
                    <div className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md border border-border bg-muted text-muted-foreground">
                      <KeyRoundIcon aria-hidden className="size-4" />
                    </div>
                    <div className="grid min-w-0 gap-0.5">
                      <span className="font-medium break-words text-foreground">{one.name}</span>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        Made {formatDate(one.created_at)}, ends {formatDate(one.expires_at)}.{" "}
                        {one.last_used_at
                          ? `Last used ${formatDateTime(one.last_used_at)}.`
                          : "Never used."}
                      </span>
                    </div>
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
          </CardContent>
        </Card>
      )}
    </div>
  );
}
