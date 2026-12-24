import { MonitorIcon, ShieldAlertIcon, SmartphoneIcon } from "lucide-react";
import { useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useOwnSessions } from "@/api/queries";
import type { OwnSession } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
    return <LoadingState label="Loading your sessions" rows={4} />;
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
        <p
          ref={said}
          tabIndex={-1}
          role="status"
          className="font-medium text-foreground tabular-nums outline-none"
        >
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
        <Alert variant="destructive">
          <ShieldAlertIcon aria-hidden />
          <AlertDescription>{errorMessage(problem)}</AlertDescription>
        </Alert>
      )}
      <Card className="gap-0 overflow-hidden py-0">
        <CardContent className="px-0">
          <ul aria-label="Signed-in browsers" className="divide-y divide-border">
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
        </CardContent>
      </Card>
      <p className="text-xs text-muted-foreground">
        Don’t know one of these? End it, then change your password. Signing out everywhere else also
        removes your assistants’ keys. The browser and the address are what that computer told us.
      </p>
    </div>
  );
}

function Row({ session, busy, onEnd }: { session: OwnSession; busy: boolean; onEnd: () => void }) {
  const what = agentWords(session.agent);
  const Icon = isPhone(session.agent) ? SmartphoneIcon : MonitorIcon;
  return (
    <li className="flex flex-wrap items-center gap-3 px-4 py-3.5 sm:px-5">
      <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted text-muted-foreground">
        <Icon aria-hidden className="size-4" />
      </div>
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className="flex flex-wrap items-center gap-2 font-medium text-foreground">
          <span>{what}</span>
          {session.current && <Badge variant="up">This browser</Badge>}
        </p>
        <p className="text-xs text-muted-foreground tabular-nums">
          <span className="font-mono">{session.client ?? "Unknown address"}</span>
          {" · "}Signed in {formatDateTime(session.created_at)}, last used{" "}
          {formatDateTime(session.last_seen_at)}.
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
