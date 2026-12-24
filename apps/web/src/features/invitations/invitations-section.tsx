import { LinkIcon } from "lucide-react";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { useInvitations, useSignInWays, useUsers } from "@/api/queries";
import type { NewLink, Role } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDateTime } from "@/lib/format";

import { NewLinkBox } from "./new-link-box";

const NEW: Record<Role, string> = {
  viewer: "Someone new, as a viewer",
  trader: "Someone new, as a trader",
  admin: "Someone new, as an admin",
};
const ROLE_NAMES = Object.keys(NEW) as Role[];

/** Links that let one person in. Without a mail server the admin sends them. */
export function InvitationsSection() {
  const api = useApi();
  const id = useId();
  const { data: links, error, refetch } = useInvitations();
  const users = useUsers().data;
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const email = useRef<HTMLInputElement>(null);
  const mails = useSignInWays(null).data?.forgot_password ?? false;
  const [whom, setWhom] = useState("new:viewer");
  const [made, setMade] = useState<{ link: NewLink; title: string } | null>(null);

  const make = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const [kind, value = ""] = [whom.slice(0, 4), whom.slice(4)];
    setMade(null);
    await action.run(async () => {
      if (kind === "new:") {
        const address = email.current?.value.trim() ?? "";
        setMade({
          link: await (address ? api.invite(value as Role, address) : api.invite(value as Role)),
          title: "Link to join",
        });
      } else {
        setMade({ link: await api.makePasswordLink(value), title: `New password for ${value}` });
      }
    });
    void refetch();
  };
  const withdraw = async (link: string) => {
    if (await action.run(() => api.withdrawInvitation(link))) setMade(null);
    void refetch();
  };

  return (
    <section aria-label="Links" className="grid gap-4 rounded-lg border bg-card p-4 sm:p-5">
      <div className="grid gap-1">
        <h2 className="font-medium">Links to join, or to choose a new password</h2>
        <p className="max-w-prose text-muted-foreground">
          {mails
            ? "With an e-mail address the app sends the link itself. Without one, it shows the link here and you pass it on."
            : "The app sends no e-mail. Make a link here and send it to the person yourself."}{" "}
          They choose their own password, so nobody else ever knows it.
        </p>
      </div>
      <form onSubmit={(event) => void make(event)} className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-whom`}>Who is it for?</Label>
          <select
            id={`${id}-whom`}
            value={whom}
            onChange={(event) => setWhom(event.target.value)}
            className="h-8 min-w-56 rounded-md border bg-background px-2 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <optgroup label="To join">
              {ROLE_NAMES.map((role) => (
                <option key={role} value={`new:${role}`}>
                  {NEW[role]}
                </option>
              ))}
            </optgroup>
            {users && users.length > 0 && (
              <optgroup label="A new password">
                {users.map(({ name }) => (
                  <option key={name} value={`own:${name}`}>
                    {name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        </div>
        {whom.startsWith("new:") && (
          <div className="grid min-w-0 gap-1.5">
            <Label htmlFor={`${id}-email`}>E-mail address (optional)</Label>
            <Input
              ref={email}
              id={`${id}-email`}
              type="email"
              autoComplete="off"
              maxLength={254}
              readOnly={action.busy}
              className="h-8 w-64 max-w-full"
            />
          </div>
        )}
        <Button ref={button} type="submit" size="sm" disabled={action.busy}>
          <LinkIcon aria-hidden /> {action.busy ? "Making the link" : "Make a link"}
        </Button>
      </form>
      <ActionResult action={action} button={button} />
      {made && <NewLinkBox {...made} onClose={() => setMade(null)} />}
      {!links && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!links && !error && <LoadingState label="Loading links" rows={2} />}
      {links && links.length === 0 && (
        <p className="text-muted-foreground">No link is waiting to be used.</p>
      )}
      {links && links.length > 0 && (
        <ul className="divide-y rounded-md border" aria-label="Links that still work">
          {links.map((link) => (
            <li
              key={link.id}
              className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
            >
              <span>
                <span className="block font-medium">
                  {link.user ? `New password for ${link.user}` : `To join as ${link.role}`}
                </span>
                <span className="block text-muted-foreground">
                  {link.email && <span className="break-all">For {link.email}. </span>}
                  {link.created_at && `Made ${formatDateTime(link.created_at)}. `}
                  Works until {formatDateTime(link.expires_at)}
                </span>
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={action.busy}
                onClick={() => void withdraw(link.id)}
              >
                Withdraw
                <span className="sr-only">
                  {" "}
                  the link {link.user ? `for ${link.user}` : `to join as ${link.role}`}
                </span>
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
