import { MonitorIcon, SmartphoneIcon } from "lucide-react";
import { useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useOwnSessions } from "@/api/queries";
import type { OwnSession } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useSignOut } from "@/features/session/use-sign-out";
import { formatDateTime } from "@/lib/format";

import { agentWords, isPhone } from "./agent-words";

export function SessionsPage() {
  const api = useApi();
  const signOut = useSignOut();
  const { data, error, refetch } = useOwnSessions();
  const said = useRef<HTMLParagraphElement>(null);
  const [busy, setBusy] = useState(false);
  const [words, setWords] = useState("");
  const [problem, setProblem] = useState<unknown>(null);

  if (!data) {
    if (error instanceof ApiError && error.code === "unsupported") {
      return <EmptyState title="No sessions here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading your sessions" />;
  }
  if (!data.length) {
    return (
      <EmptyState title="Nobody has to sign in here yet">
        Once there is an account, every signed-in browser of yours shows here.
      </EmptyState>
    );
  }
  const run = async (work: () => Promise<string>) => {
    setBusy(true);
    setProblem(null);
    setWords("");
    try {
      setWords(await work());
      // The button that was pressed is about to go away.
      said.current?.focus();
    } catch (reason) {
      setProblem(reason);
    }
    await refetch();
    setBusy(false);
  };
  const others = data.length - 1;
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p ref={said} tabIndex={-1} role="status" className="outline-none">
          {words || (others === 0 ? "Only this one." : `This one and ${others} more.`)}
        </p>
        <Button
          size="sm"
          variant="outline"
          disabled={busy || others === 0}
          onClick={() =>
            void run(async () => {
              const ended = await api.endOtherSessions();
              return ended === 1 ? "One other session ended." : `${ended} other sessions ended.`;
            })
          }
        >
          Sign out everywhere else
        </Button>
      </div>
      {problem !== null && (
        <p role="alert" className="text-destructive">
          {errorMessage(problem)}
        </p>
      )}
      <ul className="divide-y rounded-lg border bg-card">
        {data.map((session) => (
          <Row
            key={session.id}
            session={session}
            busy={busy}
            onEnd={() =>
              void run(async () => {
                if (session.current) {
                  await signOut();
                  return "";
                }
                await api.endSession(session.id);
                return `${agentWords(session.agent)} was signed out.`;
              })
            }
          />
        ))}
      </ul>
      <p className="text-muted-foreground">
        Don’t know one of these? End it, then change your password. The browser and the address are
        what that computer told us.
      </p>
    </div>
  );
}

function Row({ session, busy, onEnd }: { session: OwnSession; busy: boolean; onEnd: () => void }) {
  const what = agentWords(session.agent);
  const Icon = isPhone(session.agent) ? SmartphoneIcon : MonitorIcon;
  return (
    <li className="flex items-center gap-3 p-3 sm:px-4">
      <Icon aria-hidden className="size-5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
          {what}
          {session.current && <Badge variant="secondary">This browser</Badge>}
        </p>
        <p className="text-muted-foreground">
          {session.client ?? "Unknown address"}. Signed in {formatDateTime(session.created_at)},
          last used {formatDateTime(session.last_seen_at)}.
        </p>
      </div>
      <Button
        size="xs"
        variant="outline"
        disabled={busy}
        aria-label={session.current ? "Sign out here" : `Sign out ${what}, ${session.client ?? ""}`}
        onClick={onEnd}
      >
        Sign out
      </Button>
    </li>
  );
}
