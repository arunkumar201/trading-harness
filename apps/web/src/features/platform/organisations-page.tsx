import { Building2Icon } from "lucide-react";
import { useQueryState } from "nuqs";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { useOrganisations, usePlatformActivity, useSession } from "@/api/queries";
import type { Customer, NewLink } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { actionWords, actorWords } from "@/features/audit/action-words";
import { NewLinkBox } from "@/features/invitations";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDate, formatDateTime } from "@/lib/format";

import { CustomerPlanDialog } from "./customer-plan-dialog";

const SLUG = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/;

/** The customers on this server. An operator sees that they are there, and nothing inside them. */
export function OrganisationsPage() {
  const operator = useSession().data?.operator;
  if (!operator) {
    return (
      <EmptyState title="For operators only">
        Only whoever runs this server can manage its organisations.
      </EmptyState>
    );
  }
  return <Organisations />;
}

function Organisations() {
  const api = useApi();
  const { data, error, refetch } = useOrganisations();
  const activity = usePlatformActivity();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [made, setMade] = useState<{ link: NewLink; title: string } | null>(null);
  const [added, setAdded] = useState<{ slug: string; name: string } | null>(null);
  const [suspending, setSuspending] = useState<Customer | null>(null);
  const [planOf, setPlanOf] = useQueryState("plan");
  const [closing, setClosing] = useState<Customer | null>(null);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading organisations" variant="cards" />;
  }
  const planned = data.organisations.find((one) => one.slug === planOf);
  const act = async (work: () => Promise<unknown>) => {
    setMade(null);
    setAdded(null);
    const done = await action.run(work);
    void refetch();
    void activity.refetch();
    return done;
  };
  const invite = ({ slug, name }: Pick<Customer, "slug" | "name">) =>
    act(async () =>
      setMade({ link: await api.inviteAdmin(slug), title: `Link for an admin of ${name}` }),
    );
  return (
    <div className="grid gap-5">
      <ActionResult action={action} button={button} />
      {added && (
        <Alert role="status" variant="info" className="items-center">
          <AlertDescription className="flex w-full flex-wrap items-center justify-between gap-2 text-foreground">
            <span>
              {added.name} was added. Nobody can sign in there until its first admin has a link.
            </span>
            <Button size="sm" disabled={action.busy} onClick={() => void invite(added)}>
              Make the link for its admin
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {made && <NewLinkBox {...made} onClose={() => setMade(null)} />}
      <Card className="gap-0 overflow-hidden py-0">
        <CardContent className="px-0">
          <ul className="divide-y divide-border" aria-label="Organisations">
            {data.organisations.map((one) => (
              <li
                key={one.slug}
                className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5 px-4 py-3.5 sm:px-5"
              >
                <div className="grid min-w-0 gap-1">
                  <h2 className="flex items-center gap-2 font-medium text-foreground">
                    <Building2Icon aria-hidden className="size-4 text-muted-foreground" />
                    <span className="truncate">{one.name}</span>
                    {one.suspended && (
                      <Badge variant="destructive">{one.closed_at ? "Closed" : "Suspended"}</Badge>
                    )}
                  </h2>
                  <p className="text-xs text-muted-foreground tabular-nums">
                    {one.people === 1 ? "1 person" : `${one.people ?? 0} people`}, since{" "}
                    {formatDate(one.created_at)}. Signs in at{" "}
                    <span className="font-mono break-all">{signInAt(one.slug)}</span>
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" size="sm" onClick={() => void setPlanOf(one.slug)}>
                    Plan and limits
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={action.busy || one.suspended}
                    onClick={() => void invite(one)}
                  >
                    Link for an admin
                  </Button>
                  {one.slug !== "default" && !one.closed_at && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={action.busy}
                      onClick={() => setClosing(one)}
                    >
                      Close
                    </Button>
                  )}
                  {one.slug !== "default" && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={action.busy}
                      onClick={() =>
                        one.suspended
                          ? void act(() => api.changeOrganisation(one.slug, { suspended: false }))
                          : setSuspending(one)
                      }
                    >
                      {one.suspended ? "Open again" : "Suspend"}
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      {planned && (
        <CustomerPlanDialog
          key={planned.slug}
          customer={planned}
          onClose={() => void setPlanOf(null)}
        />
      )}
      {data.why_no_more ? (
        <EmptyState title="No other organisation can be added yet">{data.why_no_more}</EmptyState>
      ) : (
        <NewOrganisation
          busy={action.busy}
          button={button}
          onAdd={async (slug, name) => {
            const added = await act(() => api.addOrganisation({ slug, name }));
            if (added) setAdded({ slug, name });
            return added;
          }}
        />
      )}
      <Activity activity={activity} />
      <AlertDialog open={suspending !== null} onOpenChange={(open) => !open && setSuspending(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Suspend {suspending?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              Everyone there is signed out and can’t sign in, and their paper orders and alerts
              stop. Nothing is deleted, and you can open it again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it open</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const slug = suspending?.slug;
                if (slug) void act(() => api.changeOrganisation(slug, { suspended: true }));
              }}
            >
              Suspend
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <AlertDialog open={closing !== null} onOpenChange={(open) => !open && setClosing(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Close {closing?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              For a customer who has left. Everyone there is signed out, and paper orders and alerts
              stop. The data is kept for a while, and then whoever runs the server may delete it for
              good. Until then you can open it again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const slug = closing?.slug;
                if (slug) void act(() => api.changeOrganisation(slug, { closed: true }));
              }}
            >
              Close the organisation
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/** "Acme Capital Ltd." becomes "acme-capital-ltd". */
const slugOf = (name: string): string =>
  name
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .slice(0, 32)
    .replace(/^-|-$/g, "");

/** What operators did to the organisations. What happens inside one is in its own log. */
function Activity({ activity }: { activity: ReturnType<typeof usePlatformActivity> }) {
  const entries = activity.data?.pages.flatMap((page) => page.entries);
  if (!entries) {
    if (!activity.error) return <LoadingState label="Loading what was done" />;
    return <ErrorState error={activity.error} onRetry={() => void activity.refetch()} />;
  }
  return (
    <section aria-labelledby="platform-activity">
      <Card className="gap-0 overflow-hidden py-0">
        <CardHeader className="border-b border-border py-3.5">
          <CardTitle>
            <h2 id="platform-activity" className="text-base font-semibold tracking-tight">
              What was done to organisations
            </h2>
          </CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          {entries.length === 0 ? (
            <p className="px-5 py-4 text-sm text-muted-foreground">
              Nothing yet. Adding, suspending or closing one, and a new plan, show here.
            </p>
          ) : (
            <ul aria-labelledby="platform-activity" className="divide-y divide-border">
              {entries.map(({ seq, at, actor, action, organisation }) => (
                <li key={seq} className="px-5 py-3">
                  <span className="text-sm text-foreground">
                    {actionWords(action)}
                    {organisation && `: ${organisation}`}
                  </span>
                  <span className="block text-xs text-muted-foreground tabular-nums">
                    {actorWords(actor)}, {formatDateTime(at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {activity.hasNextPage && (
            <div className="border-t border-border px-5 py-3">
              <Button
                size="sm"
                variant="outline"
                disabled={activity.isFetchingNextPage}
                onClick={() => void activity.fetchNextPage()}
              >
                Show older
              </Button>
            </div>
          )}
          {activity.isFetchNextPageError && (
            <p role="alert" className="px-5 pb-3 text-xs text-destructive">
              Older entries did not load.
            </p>
          )}
        </CardContent>
      </Card>
    </section>
  );
}

const signInAt = (slug: string): string =>
  slug === "default" ? `${location.origin}/sign-in` : `${location.origin}/o/${slug}`;

function NewOrganisation({
  busy,
  button,
  onAdd,
}: {
  busy: boolean;
  button: React.RefObject<HTMLButtonElement | null>;
  /** Resolves to true when it was added. */
  onAdd: (slug: string, name: string) => Promise<boolean>;
}) {
  const id = useId();
  const [name, setName] = useState("");
  // Until somebody types an address, it follows the name.
  const [typed, setTyped] = useState<string | null>(null);
  const slug = typed ?? slugOf(name);
  const [problem, setProblem] = useState<string | null>(null);
  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!name.trim()) return setProblem("Give it a name.");
    if (slug.length < 2 || !SLUG.test(slug)) {
      return setProblem("Use 2 to 32 small letters, digits and dashes for the address.");
    }
    setProblem(null);
    if (!(await onAdd(slug, name.trim()))) return;
    setName("");
    setTyped(null);
  };
  return (
    <Card className="gap-4 py-5">
      <CardHeader>
        <CardTitle>
          <h2 className="text-base font-semibold tracking-tight">Add an organisation</h2>
        </CardTitle>
        <CardDescription className="max-w-prose">
          It starts empty. Make a link for its first admin next, who invites everyone else.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          noValidate
          aria-label="Add an organisation"
          onSubmit={(event) => void submit(event)}
          className="grid gap-4"
        >
          <div className="flex flex-wrap items-start gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-name`}>Name</Label>
              <Input
                id={`${id}-name`}
                maxLength={80}
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="h-8 w-64"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-slug`}>End of its sign-in address</Label>
              <Input
                id={`${id}-slug`}
                maxLength={32}
                autoCapitalize="none"
                spellCheck={false}
                value={slug}
                onChange={(event) => setTyped(event.target.value.toLowerCase())}
                aria-describedby={`${id}-slug-hint`}
                className="h-8 w-64 font-mono text-xs"
              />
              <p id={`${id}-slug-hint`} className="text-xs text-muted-foreground">
                They sign in at {signInAt(slug || "…")}. It can’t change later.
              </p>
            </div>
          </div>
          {problem && (
            <Alert variant="destructive">
              <AlertDescription>{problem}</AlertDescription>
            </Alert>
          )}
          <Button ref={button} type="submit" size="sm" disabled={busy} className="w-fit">
            Add the organisation
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
